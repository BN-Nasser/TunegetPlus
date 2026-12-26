/* Spotify tab logic + wiring checks. Run: npm test (node, no deps).
   Pure JS logic is extracted from www/index.html so the shipped code
   itself is what gets tested, not a copy. */
'use strict';
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'www/index.html'), 'utf8');
const plugin = fs.readFileSync(path.join(root,
  'android/app/src/main/java/com/bnnasser/tuneget/TunegetPlugin.java'),
  'utf8');
const logic = fs.readFileSync(path.join(root,
  'android/app/src/main/java/com/bnnasser/tuneget/SpotifyLogic.java'),
  'utf8');

const block = html.match(
  /\/\* SPOTIFY-LOGIC-START[\s\S]*?SPOTIFY-LOGIC-END \*\//);
assert(block, 'spotify logic block present');
const mod = { exports: {} };
new Function('module', 'exports', block[0])(mod, mod.exports);
const { sanitizeFolderName, dedupeFolderName, parseSpotify,
        extractSpotifyLinks, planRename } = mod.exports;

let n = 0;
const eq = (a, b, msg) => { assert.deepStrictEqual(a, b, msg); n++; };

// --- folder sanitizing: traversal can never escape the base ---
eq(sanitizeFolderName('../../etc/passwd'), 'etc passwd');
eq(sanitizeFolderName('..\\..\\Windows'), 'Windows');
eq(sanitizeFolderName('a/b\\c:d*e?f"g<h>i|j'), 'a b c d e f g h i j');
eq(sanitizeFolderName('...'), 'Spotify playlist');
eq(sanitizeFolderName(''), 'Spotify playlist');
eq(sanitizeFolderName('  Chill   Focus  '), 'Chill Focus');
eq(sanitizeFolderName('أغاني الصباح'), 'أغاني الصباح'); // Arabic kept
eq(sanitizeFolderName('CON'), 'CON playlist');
eq(sanitizeFolderName('x'.repeat(200)).length, 80);
assert(!/[\\/]/.test(sanitizeFolderName('a/b\\c'))); n++;

// --- dedupe (case-insensitive, like shared storage) ---
eq(dedupeFolderName('Mix', []), 'Mix');
eq(dedupeFolderName('Mix', ['mix']), 'Mix (2)');
eq(dedupeFolderName('Mix', ['Mix', 'Mix (2)']), 'Mix (3)');
eq(dedupeFolderName('../Mix', ['Mix']), 'Mix (2)');

// --- link parsing / multi-link paste & share text ---
eq(parseSpotify('https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x'),
   { kind: 'playlist', id: '37i9dQZF1DXcBWIGoYBM5M' });
eq(parseSpotify('https://open.spotify.com/intl-ar/album/ABC123'),
   { kind: 'album', id: 'ABC123' });
eq(parseSpotify('spotify:track:XYZ789'), { kind: 'track', id: 'XYZ789' });
eq(parseSpotify('https://youtube.com/watch?v=abc'), null);
eq(extractSpotifyLinks([
  'https://open.spotify.com/playlist/AAA111?si=1',
  'check this https://open.spotify.com/album/BBB222 out',
  'https://open.spotify.com/playlist/AAA111', // duplicate
  'spotify:playlist:CCC333',
  'https://www.youtube.com/watch?v=nope',
].join('\n')), [
  'https://open.spotify.com/playlist/AAA111',
  'https://open.spotify.com/album/BBB222',
  'https://open.spotify.com/playlist/CCC333',
]);
eq(extractSpotifyLinks('shared https://spotify.link/abcXYZ with you'),
   ['https://spotify.link/abcXYZ']);
eq(extractSpotifyLinks('no links here'), []);

// --- rename-while-downloading plan ---
eq(planRename(['done', 'done', 'downloading', 'queued', 'queued']),
   { moveCompletedNow: 2, placeActiveOnFinish: 1, queuedUseNewName: 2 });
eq(planRename([]),
   { moveCompletedNow: 0, placeActiveOnFinish: 0, queuedUseNewName: 0 });

// --- UI wiring: separate tab, storage FIRST, rename affordance ---
const sp = html.indexOf('id="tab-spotify"');
assert(sp > 0, 'spotify tab exists'); n++;
assert(html.includes('data-tab="spotify"'), 'spotify nav button'); n++;
const storageAt = html.indexOf('spStorageFirst', sp);
const linksAt = html.indexOf('id="spLinks"', sp);
const listAt = html.indexOf('id="spList"', sp);
assert(storageAt > sp && storageAt < linksAt && linksAt < listAt,
  'storage choice is shown before links and playlists'); n++;
assert(html.includes('id="spPickFolder"')
  && html.includes('id="spResetFolder"'), 'choose/reset folder'); n++;
assert(html.includes('spDownloadAll'), 'download all'); n++;
assert(html.includes('applyPlaylistRename'), 'rename handler'); n++;
assert(html.includes('getSubfolder:()=>pl.folder'),
  'queued tracks read folder name at start'); n++;
assert(html.includes("extractSpotifyLinks(e.url)"),
  'shared spotify links route to spotify tab'); n++;
// 6 themes + graphite/amber preserved
for (const t of ['graphite', 'paper', 'midnight', 'forest', 'plum',
                 'sand']) {
  assert(html.includes(`[data-theme=${t}]`), 'theme ' + t); n++;
}
assert(html.includes('--acc:#e8a33d'), 'amber accent kept'); n++;
// update + widget features untouched
assert(html.includes('checkAppUpdate') && html.includes('syncWidgetStatus'),
  'update/widget preserved'); n++;

// --- native wiring ---
for (const m of ['spotifyPreview', 'renamePlaylistFolder', 'getStorage',
                 'resetStorage', 'pickFolder', 'ACTION_OPEN_DOCUMENT_TREE',
                 'takePersistableUriPermission', 'base_tree_uri',
                 'playlistFolder', 'copyIntoTree', 'stagingDir']) {
  assert(plugin.includes(m), 'plugin has ' + m); n++;
}
assert(plugin.includes('SpotifyLogic.sanitizeFolderName(subRaw)'),
  'native re-sanitizes subfolder'); n++;
assert(logic.includes('moveCompleted') && logic.includes('isTempFile'),
  'completed-file move skips active temp files'); n++;
assert(!plugin.includes('Folder choice is fixed'),
  'old fake picker removed'); n++;

console.log(`spotify_logic.test.js: ${n} checks passed`);
