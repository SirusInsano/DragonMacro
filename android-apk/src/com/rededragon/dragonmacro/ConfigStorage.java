package com.rededragon.dragonmacro;

import android.content.Context;
import android.content.SharedPreferences;

public final class ConfigStorage {
    private static final String PREFS_NAME = "dragon_macro_prefs";

    // Fallback so usado se o PackageManager nao responder (nunca em APK assinado).
    public static final int APP_VERSION_CODE = 105;
    public static final String APP_VERSION_NAME = "1.0.5";

    public static final String DEFAULT_MANIFEST_URL =
        "https://raw.githubusercontent.com/SirusInsano/DragonMacro/main/dist/update_manifest.json";
    public static final String DEFAULT_RELEASES_API_URL =
        "https://api.github.com/repos/SirusInsano/DragonMacro/releases/latest";
    public static final String DEFAULT_AA_UPSTREAM_API_URL =
        "https://api.github.com/repos/nitmas/Anime-Adventures-Macro/releases/latest";

    public static final String[] MODES = new String[] {
        "Evento Verão (Cartas)",
        "Dungeon",
        "História / Infinite",
        "Raid",
        "Portais",
        "Castelo Infinito",
        "Desafio (Challenge)"
    };

    public static final String[] ENTRY_MODES = new String[] {
        "Buscar Partida (Matchmaking)",
        "Jogar Aqui (Solo / Pod)"
    };

    private ConfigStorage() {}

    private static SharedPreferences prefs(Context ctx) {
        return ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    /** Versao real do APK instalado — a unica fonte que nao diverge do build.gradle. */
    public static int getAppVersionCode(Context ctx) {
        try {
            return ctx.getPackageManager()
                .getPackageInfo(ctx.getPackageName(), 0).versionCode;
        } catch (Throwable ignored) {
            return APP_VERSION_CODE;
        }
    }

    /** Nome da versao real do APK instalado, com fallback para a constante do build. */
    public static String getAppVersionName(Context ctx) {
        try {
            String v = ctx.getPackageManager()
                .getPackageInfo(ctx.getPackageName(), 0).versionName;
            return (v == null || v.isEmpty()) ? APP_VERSION_NAME : v;
        } catch (Throwable ignored) {
            return APP_VERSION_NAME;
        }
    }

    public static int getModeIndex(Context ctx) {
        int idx = prefs(ctx).getInt("mode_index", 0);
        if (idx < 0 || idx >= MODES.length) {
            return 0;
        }
        return idx;
    }

    public static void setModeIndex(Context ctx, int index) {
        if (index < 0 || index >= MODES.length) {
            index = 0;
        }
        prefs(ctx).edit().putInt("mode_index", index).apply();
    }

    public static String getModeLabel(Context ctx) {
        return MODES[getModeIndex(ctx)];
    }

    public static int cycleMode(Context ctx) {
        int next = (getModeIndex(ctx) + 1) % MODES.length;
        setModeIndex(ctx, next);
        return next;
    }

    public static int getEntryIndex(Context ctx) {
        int idx = prefs(ctx).getInt("entry_index", 0);
        if (idx < 0 || idx >= ENTRY_MODES.length) {
            return 0;
        }
        return idx;
    }

    public static void setEntryIndex(Context ctx, int index) {
        if (index < 0 || index >= ENTRY_MODES.length) {
            index = 0;
        }
        prefs(ctx).edit().putInt("entry_index", index).apply();
    }

    public static String getEntryLabel(Context ctx) {
        return ENTRY_MODES[getEntryIndex(ctx)];
    }

    public static int cycleEntry(Context ctx) {
        int next = (getEntryIndex(ctx) + 1) % ENTRY_MODES.length;
        setEntryIndex(ctx, next);
        return next;
    }

    public static boolean isSlotEnabled(Context ctx, int slot1To6) {
        return prefs(ctx).getBoolean("slot_" + slot1To6, true);
    }

    public static void setSlotEnabled(Context ctx, int slot1To6, boolean enabled) {
        prefs(ctx).edit().putBoolean("slot_" + slot1To6, enabled).apply();
    }

    public static boolean isAutoNextEnabled(Context ctx) {
        return prefs(ctx).getBoolean("auto_next", true);
    }

    public static void setAutoNextEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("auto_next", enabled).apply();
    }

    // Captcha / verificacao humana
    /** Auto-solve no aparelho (OCR ML Kit + teclado IME). Ativo por padrao. */
    public static boolean isCaptchaAutoSolveEnabled(Context ctx) {
        return prefs(ctx).getBoolean("captcha_autosolve", true);
    }

    public static void setCaptchaAutoSolveEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("captcha_autosolve", enabled).apply();
    }

    public static boolean isCaptchaAutoPauseEnabled(Context ctx) {
        return prefs(ctx).getBoolean("captcha_autopause", true);
    }

    public static void setCaptchaAutoPauseEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("captcha_autopause", enabled).apply();
    }

    /** Segundos de tela "travada" (sem lobby/partida/popup) antes de assumir bloqueio. */
    public static int getStallSeconds(Context ctx) {
        int s = prefs(ctx).getInt("stall_seconds", 45);
        if (s < 10) s = 10;
        if (s > 600) s = 600;
        return s;
    }

    public static void setStallSeconds(Context ctx, int seconds) {
        if (seconds < 10) seconds = 10;
        if (seconds > 600) seconds = 600;
        prefs(ctx).edit().putInt("stall_seconds", seconds).apply();
    }

    public static String getWebhookUrl(Context ctx) {
        return prefs(ctx).getString("webhook_url", "");
    }

    public static void setWebhookUrl(Context ctx, String url) {
        prefs(ctx).edit().putString("webhook_url", url != null ? url.trim() : "").apply();
    }

    public static String getManifestUrl(Context ctx) {
        return prefs(ctx).getString("manifest_url", DEFAULT_MANIFEST_URL);
    }

    public static void setManifestUrl(Context ctx, String url) {
        String clean = (url != null && !url.trim().isEmpty()) ? url.trim() : DEFAULT_MANIFEST_URL;
        prefs(ctx).edit().putString("manifest_url", clean).apply();
    }

    public static String getAaDataVersion(Context ctx) {
        return prefs(ctx).getString("aa_data_version", "v0.43.0");
    }

    public static void setAaDataVersion(Context ctx, String ver) {
        prefs(ctx).edit().putString("aa_data_version", ver != null ? ver.trim() : "v0.43.0").apply();
    }

    public static int getCoordRevision(Context ctx) {
        return prefs(ctx).getInt("coord_revision", 430);
    }

    public static void setCoordRevision(Context ctx, int rev) {
        prefs(ctx).edit().putInt("coord_revision", rev).apply();
    }

    // Preferencias de Notificacao e Auto-Update
    public static boolean isCheckOnStartupEnabled(Context ctx) {
        return prefs(ctx).getBoolean("upd_check_startup", true);
    }

    public static void setCheckOnStartupEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("upd_check_startup", enabled).apply();
    }

    public static boolean isNotifyAaUpdatesEnabled(Context ctx) {
        return prefs(ctx).getBoolean("upd_notify_aa", true);
    }

    public static void setNotifyAaUpdatesEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("upd_notify_aa", enabled).apply();
    }

    public static boolean isAutoUpdateAaDataEnabled(Context ctx) {
        return prefs(ctx).getBoolean("upd_auto_aa_data", false);
    }

    public static void setAutoUpdateAaDataEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("upd_auto_aa_data", enabled).apply();
    }

    public static boolean isAutoUpdateApkEnabled(Context ctx) {
        return prefs(ctx).getBoolean("upd_auto_apk", false);
    }

    public static void setAutoUpdateApkEnabled(Context ctx, boolean enabled) {
        prefs(ctx).edit().putBoolean("upd_auto_apk", enabled).apply();
    }

    public static String getPendingUpdateBanner(Context ctx) {
        return prefs(ctx).getString("pending_update_banner", "");
    }

    public static void setPendingUpdateBanner(Context ctx, String banner) {
        prefs(ctx).edit().putString("pending_update_banner", banner != null ? banner : "").apply();
    }

    public static String getLatestApkDownloadUrl(Context ctx) {
        return prefs(ctx).getString("latest_apk_url", "");
    }

    public static void setLatestApkDownloadUrl(Context ctx, String url) {
        prefs(ctx).edit().putString("latest_apk_url", url != null ? url : "").apply();
    }

    // Coordenadas dinamicas atualizaveis via OTA sem quebrar config do usuario
    public static int[] getCoord(Context ctx, String key, int defaultX, int defaultY) {
        SharedPreferences p = prefs(ctx);
        int x = p.getInt("coord_" + key + "_x", defaultX);
        int y = p.getInt("coord_" + key + "_y", defaultY);
        return new int[] { x, y };
    }

    public static void setCoord(Context ctx, String key, int x, int y) {
        prefs(ctx).edit()
            .putInt("coord_" + key + "_x", x)
            .putInt("coord_" + key + "_y", y)
            .apply();
    }
}
