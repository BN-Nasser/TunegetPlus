package com.bnnasser.tuneget;

import android.content.Intent;
import android.os.Bundle;

import com.getcapacitor.BridgeActivity;
import com.getcapacitor.Plugin;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(TunegetPlugin.class);
        super.onCreate(savedInstanceState);
        // Best-effort background update check (alarm); launch check in JS.
        UpdateNotifier.schedule(this);
        handleIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    private void handleIntent(Intent intent) {
        if (intent == null) return;
        String route = "";
        if (intent.getBooleanExtra("openUpdate", false)) {
            route = "update";
        } else if (Intent.ACTION_VIEW.equals(intent.getAction())
                && intent.getData() != null) {
            route = UpdateLogic.routeOf(intent.getData().toString());
        }
        if (!route.isEmpty()) {
            String r = route;
            getBridge().getWebView().postDelayed(() -> {
                Plugin p = getBridge().getPlugin("Tuneget").getInstance();
                if (p instanceof TunegetPlugin) {
                    ((TunegetPlugin) p).emitRoute(r);
                }
            }, 600);
            return;
        }
        handleShare(intent);
    }

    private void handleShare(Intent intent) {
        String url = null;
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            url = intent.getStringExtra(Intent.EXTRA_TEXT);
        } else if (Intent.ACTION_VIEW.equals(intent.getAction())
                && intent.getData() != null) {
            url = intent.getData().toString();
        }
        if (url == null || url.trim().isEmpty()) return;
        String shared = url.trim();
        getBridge().getWebView().postDelayed(() -> {
            Plugin p = getBridge().getPlugin("Tuneget").getInstance();
            if (p instanceof TunegetPlugin) {
                ((TunegetPlugin) p).emitSharedUrl(shared);
            }
        }, 600);
    }
}
