import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { app } from 'electron';
let processHandle;
let port = 0;
let token = '';
export function startSidecar() {
    return new Promise((resolve, reject) => {
        const server = createServer();
        server.listen(0, '127.0.0.1', () => {
            const address = server.address();
            if (!address || typeof address === 'string')
                return reject(new Error('Could not reserve sidecar port'));
            port = address.port;
            server.close();
            token = randomBytes(24).toString('hex');
            const script = path.join(app.getAppPath(), '..', 'core', 'app', 'main.py');
            const coreRoot = path.dirname(path.dirname(script));
            const workspaceRoot = path.dirname(path.dirname(coreRoot));
            const projectPython = path.join(workspaceRoot, '.venv', 'bin', 'python');
            const pythonCommand = process.env.VIDFLOW_PYTHON || (existsSync(projectPython) ? projectPython : '/usr/bin/python3.10');
            const pythonArgs = ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(port)];
            processHandle = spawn(pythonCommand, pythonArgs, {
                cwd: coreRoot,
                env: { ...process.env, PYTHONPATH: coreRoot, VIDFLOW_SIDECAR_TOKEN: token },
                stdio: ['ignore', 'pipe', 'pipe']
            });
            processHandle.stdout?.on('data', (data) => console.log(`[VidFlow Sidecar] ${data.toString().trim()}`));
            processHandle.stderr?.on('data', (data) => console.error(`[VidFlow Sidecar] ${data.toString().trim()}`));
            processHandle.once('error', reject);
            processHandle.once('exit', (code) => {
                if (code && code !== 0)
                    reject(new Error(`Sidecar exited with code ${code}`));
            });
            void (async () => {
                for (let attempt = 0; attempt < 50; attempt += 1) {
                    try {
                        const response = await fetch(`http://127.0.0.1:${port}/api/v1/health`, { headers: { 'X-VidFlow-Token': token } });
                        if (response.ok) {
                            resolve({ port, token });
                            return;
                        }
                    }
                    catch {
                        // The sidecar may need a moment to bind its reserved port.
                    }
                    await new Promise((wait) => setTimeout(wait, 100));
                }
                reject(new Error(`Sidecar did not become ready on 127.0.0.1:${port}`));
            })();
        });
        server.once('error', reject);
    });
}
export function stopSidecar() { processHandle?.kill(); processHandle = undefined; }
