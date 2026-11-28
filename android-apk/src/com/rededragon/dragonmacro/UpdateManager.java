package com.rededragon.dragonmacro;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;

public final class UpdateManager {

    public interface UpdateCallback {
        void onResult(
            boolean hasAppUpdate,
            String remoteAppVersion,
            boolean hasAaUpdate,
            String remoteAaVersion,
            boolean autoAppliedAa,
            String summaryText
        );
    }

    private static final String UPDATE_CHANNEL_ID = "dragon_macro_updates_channel";
    private static final int NOTIF_AA_UPDATE_ID = 2001;
    private static final int NOTIF_APP_UPDATE_ID = 2002;

    private UpdateManager() {}

    /**
     * Verifica online se saiu:
     * 1) Nova atualizacao do nosso DragonMacro APK
     * 2) Nova atualizacao de dados do Macro do Anime Adventures (AA)
     * Mostra notificacao nativa na barra do Android e, se Auto-Update estiver ativo,
     * atualiza os dados do AA (e/ou baixa o novo APK) automaticamente sem perder as configuracoes do jogador!
     */
    public static void checkUpdatesAsync(
        final Context ctx,
        final boolean isManualClick,
        final UpdateCallback callback
    ) {
        final Context appCtx = ctx.getApplicationContext();
        final Handler mainHandler = new Handler(Looper.getMainLooper());

        new Thread(new Runnable() {
            @Override
            public void run() {
                String localAppVer = ConfigStorage.getAppVersionName(appCtx);
                int localAppCode = ConfigStorage.getAppVersionCode(appCtx);
                String localAaVer = ConfigStorage.getAaDataVersion(appCtx);
                int localAaRev = ConfigStorage.getCoordRevision(appCtx);

                String remoteAppVer = localAppVer;
                int remoteAppCode = localAppCode;
                String remoteAaVer = localAaVer;
                int remoteAaRev = localAaRev;
                String apkUrl = "";
                String aaChangelog = "";
                String appChangelog = "";
                JSONObject mobileCoords = null;
                boolean remoteReachable = false;

                // 1. Consultar nosso Manifesto de Update (DragonMacro + AA Data).
                // Se o manifesto estiver fora do ar, cai para a release publicada no GitHub.
                try {
                    String body = httpGetString(ConfigStorage.getManifestUrl(appCtx));
                    if (body == null || body.isEmpty()) {
                        String releaseBody = httpGetString(ConfigStorage.DEFAULT_RELEASES_API_URL);
                        if (releaseBody != null && !releaseBody.isEmpty()) {
                            JSONObject release = releaseAsManifest(releaseBody);
                            if (release.length() > 0) body = release.toString();
                        }
                    }
                    if (body != null && !body.isEmpty()) {
                        JSONObject json = new JSONObject(body);
                        remoteAppVer = json.optString("app_version", localAppVer);
                        remoteAppCode = json.optInt("app_version_code", localAppCode);
                        remoteAaVer = json.optString("aa_data_version", localAaVer);
                        remoteAaRev = json.optInt("aa_data_revision", localAaRev);
                        apkUrl = json.optString("apk_download_url", "");
                        aaChangelog = json.optString("aa_changelog", "");
                        appChangelog = json.optString("app_changelog", "");
                        mobileCoords = json.optJSONObject("mobile_coords");
                        remoteReachable = true;
                    }
                } catch (Throwable ignored) {}

                // 1b. Sem rede, o manifesto empacotado no APK serve de seed de coordenadas AA.
                if (!remoteReachable) {
                    String seeded = readAssetString(appCtx, "update_manifest.json");
                    if (seeded != null && !seeded.isEmpty()) {
                        try {
                            JSONObject json = new JSONObject(seeded);
                            remoteAaVer = json.optString("aa_data_version", localAaVer);
                            remoteAaRev = json.optInt("aa_data_revision", localAaRev);
                            mobileCoords = json.optJSONObject("mobile_coords");
                        } catch (Throwable ignored) {}
                    }
                }

                // 2. Consultar também a API oficial de Releases do Macro AA caso haja nova tag
                try {
                    String ghBody = httpGetString(ConfigStorage.DEFAULT_AA_UPSTREAM_API_URL);
                    if (ghBody != null && !ghBody.isEmpty()) {
                        JSONObject gh = new JSONObject(ghBody);
                        String tag = gh.optString("tag_name", "").trim();
                        if (!tag.isEmpty() && isVersionNewer(tag, remoteAaVer)) {
                            remoteAaVer = tag;
                            if (aaChangelog.isEmpty()) {
                                aaChangelog = gh.optString("name", "Nova release oficial do Macro AA detectada!");
                            }
                        }
                    }
                } catch (Throwable ignored) {}

                final boolean hasAppUpdate =
                    (remoteAppCode > localAppCode) || isVersionNewer(remoteAppVer, localAppVer);
                final boolean hasAaUpdate =
                    (remoteAaRev > localAaRev) || isVersionNewer(remoteAaVer, localAaVer);

                boolean autoAppliedAa = false;

                if (!apkUrl.isEmpty()) {
                    ConfigStorage.setLatestApkDownloadUrl(appCtx, apkUrl);
                }

                // Se saiu update do Macro do AA:
                if (hasAaUpdate) {
                    if (ConfigStorage.isAutoUpdateAaDataEnabled(appCtx)) {
                        applyAaDataUpdatePreservingUserConfig(appCtx, remoteAaVer, remoteAaRev, mobileCoords);
                        autoAppliedAa = true;
                    }
                    if (ConfigStorage.isNotifyAaUpdatesEnabled(appCtx)) {
                        String notifTitle = autoAppliedAa
                            ? "🔥 Macro do AA atualizado sozinho (" + remoteAaVer + ")!"
                            : "🔔 Saiu Update do Macro do Anime Adventures (" + remoteAaVer + ")!";
                        String notifMsg = autoAppliedAa
                            ? "Novos mapas e coordenadas aplicados automaticamente sem alterar suas opções!"
                            : (aaChangelog.isEmpty()
                                ? "Nova versão " + remoteAaVer + " disponível no DragonMacro!"
                                : aaChangelog);
                        showSystemNotification(appCtx, NOTIF_AA_UPDATE_ID, notifTitle, notifMsg);
                        ConfigStorage.setPendingUpdateBanner(appCtx, notifTitle);
                    }
                }

                // Se saiu update do nosso DragonMacro APK:
                if (hasAppUpdate) {
                    String appTitle = "🐉 Nova versão do DragonMacro APK (v" + remoteAppVer + ")!";
                    String appMsg = appChangelog.isEmpty()
                        ? "Toque para atualizar seu aplicativo DragonMacro."
                        : appChangelog;
                    showSystemNotification(appCtx, NOTIF_APP_UPDATE_ID, appTitle, appMsg);
                    ConfigStorage.setPendingUpdateBanner(appCtx, appTitle);

                    if (ConfigStorage.isAutoUpdateApkEnabled(appCtx) && !apkUrl.isEmpty()) {
                        downloadAndInstallApkAsync(appCtx, apkUrl);
                    }
                }

                if (!hasAaUpdate && !hasAppUpdate) {
                    ConfigStorage.setPendingUpdateBanner(appCtx, "");
                }

                final StringBuilder sb = new StringBuilder();
                sb.append("• App APK: v").append(localAppVer);
                if (hasAppUpdate) {
                    sb.append(" -> NOVA VERSÃO v").append(remoteAppVer).append(" DISPONÍVEL!");
                } else {
                    sb.append(" (atualizado)");
                }
                sb.append("\n• Dados Macro AA: ").append(autoAppliedAa ? remoteAaVer : localAaVer);
                if (hasAaUpdate) {
                    if (autoAppliedAa) {
                        sb.append(" (ATUALIZADO SOZINHO AGORA! Config preservada)");
                    } else {
                        sb.append(" -> NOVO UPDATE ").append(remoteAaVer).append(" DISPONÍVEL!");
                    }
                } else {
                    sb.append(" (atualizado)");
                }

                final String finalRemoteAppVer = remoteAppVer;
                final String finalRemoteAaVer = remoteAaVer;
                final boolean finalAutoApplied = autoAppliedAa;
                final String summary = sb.toString();

                mainHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        if (isManualClick) {
                            if (hasAaUpdate || hasAppUpdate) {
                                Toast.makeText(
                                    appCtx,
                                    finalAutoApplied
                                        ? "Update do AA aplicado automaticamente!"
                                        : "Nova atualização encontrada!",
                                    Toast.LENGTH_LONG
                                ).show();
                            } else {
                                Toast.makeText(
                                    appCtx,
                                    "Tudo atualizado! Nenhuma nova atualização pendente.",
                                    Toast.LENGTH_SHORT
                                ).show();
                            }
                        }
                        if (callback != null) {
                            callback.onResult(
                                hasAppUpdate,
                                finalRemoteAppVer,
                                hasAaUpdate,
                                finalRemoteAaVer,
                                finalAutoApplied,
                                summary
                            );
                        }
                    }
                });
            }
        }, "DragonMacroUpdateChecker").start();
    }

    /**
     * Aplica novas coordenadas/rotas do Macro AA preservando 100% das escolhas do jogador (Modo, Slots 1-6, Webhook).
     */
    public static void applyAaDataUpdatePreservingUserConfig(
        Context ctx,
        String newAaVersion,
        int newRevision,
        JSONObject mobileCoords
    ) {
        if (mobileCoords != null) {
            Iterator<String> keys = mobileCoords.keys();
            while (keys.hasNext()) {
                String k = keys.next();
                JSONArray arr = mobileCoords.optJSONArray(k);
                if (arr != null && arr.length() >= 2) {
                    ConfigStorage.setCoord(ctx, k, arr.optInt(0), arr.optInt(1));
                }
            }
        }
        ConfigStorage.setAaDataVersion(ctx, newAaVersion);
        if (newRevision > ConfigStorage.getCoordRevision(ctx)) {
            ConfigStorage.setCoordRevision(ctx, newRevision);
        } else {
            ConfigStorage.setCoordRevision(ctx, ConfigStorage.getCoordRevision(ctx) + 1);
        }
    }

    /**
     * Baixa o novo DragonMacro.apk e abre o instalador nativo do Android para atualizar o aplicativo.
     */
    public static void downloadAndInstallApkAsync(final Context ctx, final String apkUrl) {
        final Context appCtx = ctx.getApplicationContext();
        final Handler mainHandler = new Handler(Looper.getMainLooper());

        if (apkUrl == null || apkUrl.trim().isEmpty()) {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    Toast.makeText(appCtx, "URL do APK de atualização ainda não configurada.", Toast.LENGTH_SHORT).show();
                }
            });
            return;
        }

        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                Toast.makeText(appCtx, "⬇️ Baixando nova atualização do DragonMacro.apk...", Toast.LENGTH_SHORT).show();
            }
        });

        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection conn = null;
                try {
                    URL url = new URL(apkUrl.trim());
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setConnectTimeout(10000);
                    conn.setReadTimeout(20000);
                    conn.setInstanceFollowRedirects(true);

                    File dir = appCtx.getExternalFilesDir("updates");
                    if (dir == null) {
                        dir = appCtx.getFilesDir();
                    }
                    if (!dir.exists()) {
                        dir.mkdirs();
                    }
                    final File outApk = new File(dir, "DragonMacro-update.apk");
                    InputStream is = conn.getInputStream();
                    FileOutputStream fos = new FileOutputStream(outApk);
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n = is.read(buf)) != -1) {
                        fos.write(buf, 0, n);
                    }
                    fos.flush();
                    fos.close();
                    is.close();

                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            openApkInstallerOrBrowser(appCtx, outApk, apkUrl);
                        }
                    });
                } catch (Throwable t) {
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            // Fallback seguro: abre o link direto do APK no navegador do Android para instalar
                            try {
                                Intent browser = new Intent(Intent.ACTION_VIEW, Uri.parse(apkUrl.trim()));
                                browser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                                appCtx.startActivity(browser);
                            } catch (Throwable ignored) {}
                        }
                    });
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }
        }, "DragonMacroApkUpdater").start();
    }

    private static void openApkInstallerOrBrowser(Context ctx, File apkFile, String fallbackUrl) {
        try {
            Intent browser = new Intent(Intent.ACTION_VIEW, Uri.parse(fallbackUrl.trim()));
            browser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(browser);
            Toast.makeText(
                ctx,
                "Pacote baixado (" + (apkFile.length() / 1024) + " KB) • Confirme a instalação do APK!",
                Toast.LENGTH_LONG
            ).show();
        } catch (Throwable ignored) {}
    }

    public static void showSystemNotification(Context ctx, int notifId, String title, String message) {
        try {
            NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return;

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                NotificationChannel chan = new NotificationChannel(
                    UPDATE_CHANNEL_ID,
                    "Atualizações DragonMacro & Macro AA",
                    NotificationManager.IMPORTANCE_HIGH
                );
                chan.setDescription("Avessa quando sai nova atualização do Macro do Anime Adventures ou do DragonMacro APK.");
                nm.createNotificationChannel(chan);
            }

            Intent openIntent = new Intent(ctx, MainActivity.class);
            int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                piFlags |= PendingIntent.FLAG_IMMUTABLE;
            }
            PendingIntent pi = PendingIntent.getActivity(ctx, notifId, openIntent, piFlags);

            Notification.Builder nb = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(ctx, UPDATE_CHANNEL_ID)
                : new Notification.Builder(ctx);

            Notification notif = nb
                .setContentTitle(title)
                .setContentText(message)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build();

            nm.notify(notifId, notif);
        } catch (Throwable ignored) {}
    }

    public static boolean isVersionNewer(String remoteVer, String localVer) {
        if (remoteVer == null || localVer == null) return false;
        String r = remoteVer.trim();
        String l = localVer.trim();
        if (r.isEmpty() || r.equalsIgnoreCase(l)) return false;
        int[] rNums = extractNumbers(r);
        int[] lNums = extractNumbers(l);
        int len = Math.max(rNums.length, lNums.length);
        for (int i = 0; i < len; i++) {
            int rv = i < rNums.length ? rNums[i] : 0;
            int lv = i < lNums.length ? lNums[i] : 0;
            if (rv != lv) {
                return rv > lv;
            }
        }
        return false;
    }

    private static int[] extractNumbers(String s) {
        String[] parts = s.replaceAll("[^0-9]+", " ").trim().split("\\s+");
        if (parts.length == 0 || parts[0].isEmpty()) {
            return new int[] { 0 };
        }
        int[] out = new int[parts.length];
        for (int i = 0; i < parts.length; i++) {
            try {
                out[i] = Integer.parseInt(parts[i]);
            } catch (NumberFormatException e) {
                out[i] = 0;
            }
        }
        return out;
    }

    /**
     * Converte a resposta da API de releases do GitHub no mesmo formato do manifesto.
     * Usado quando o arquivo update_manifest.json nao esta publicado (404).
     */
    private static JSONObject releaseAsManifest(String body) {
        JSONObject out = new JSONObject();
        try {
            JSONObject gh = new JSONObject(body);
            String tag = gh.optString("tag_name", "").trim();
            if (tag.isEmpty()) return out;

            out.put("app_version", tag.startsWith("v") ? tag : "v" + tag);
            out.put("app_version_code", 0);

            String notes = gh.optString("body", "").trim();
            if (notes.isEmpty()) notes = gh.optString("name", "").trim();
            if (!notes.isEmpty()) out.put("app_changelog", notes);

            JSONArray assets = gh.optJSONArray("assets");
            if (assets != null) {
                for (int i = 0; i < assets.length(); i++) {
                    JSONObject asset = assets.optJSONObject(i);
                    if (asset == null) continue;
                    String name = asset.optString("name", "");
                    if (!name.toLowerCase(java.util.Locale.ROOT).endsWith(".apk")) continue;
                    String downloadUrl = asset.optString("browser_download_url", "").trim();
                    if (!downloadUrl.isEmpty()) {
                        out.put("apk_download_url", downloadUrl);
                        break;
                    }
                }
            }
        } catch (Throwable ignored) {}
        return out;
    }

    private static String readAssetString(Context ctx, String name) {
        InputStream is = null;
        try {
            is = ctx.getAssets().open(name);
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = is.read(buf)) != -1) {
                bos.write(buf, 0, n);
            }
            return new String(bos.toByteArray(), StandardCharsets.UTF_8);
        } catch (Throwable ignored) {
            return null;
        } finally {
            if (is != null) {
                try { is.close(); } catch (Throwable ignored) {}
            }
        }
    }

    private static String httpGetString(String urlStr) {
        if (urlStr == null || urlStr.trim().isEmpty()) return null;
        HttpURLConnection conn = null;
        try {
            URL url = new URL(urlStr.trim());
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(7000);
            conn.setRequestMethod("GET");
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestProperty("User-Agent", "DragonMacro-Android-APK/1.0");
            int code = conn.getResponseCode();
            if (code != 200) {
                return null;
            }
            BufferedReader br = new BufferedReader(
                new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8)
            );
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) {
                sb.append(line).append('\n');
            }
            br.close();
            return sb.toString();
        } catch (Throwable t) {
            return null;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }
}
