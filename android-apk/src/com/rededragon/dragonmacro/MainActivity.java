package com.rededragon.dragonmacro;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {

    private TextView overlayStatusText;
    private TextView accessibilityStatusText;
    private Button overlayPermBtn;
    private Button accessibilityPermBtn;
    private Button modeSelectBtn;
    private Button entrySelectBtn;
    private EditText webhookInput;
    private EditText manifestUrlInput;
    private TextView updaterStatusText;
    private Button installApkUpdateBtn;

    private static final long UPDATE_POLL_MS = 60_000L;
    private final Handler updateHandler = new Handler(Looper.getMainLooper());
    private long lastUpdateCheckMs = 0L;
    private final Runnable periodicUpdateRunnable = new Runnable() {
        @Override
        public void run() {
            if (ConfigStorage.isCheckOnStartupEnabled(MainActivity.this)) {
                triggerOnlineUpdateCheck(false);
            }
            updateHandler.postDelayed(this, UPDATE_POLL_MS);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(buildMainScreen());

        if (ConfigStorage.isCheckOnStartupEnabled(this)) {
            triggerOnlineUpdateCheck(false);
            updateHandler.postDelayed(periodicUpdateRunnable, UPDATE_POLL_MS);
        }
        if (Settings.canDrawOverlays(this)) {
            startFloatingOverlay(FloatingMacroService.ACTION_SHOW_BUBBLE);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshPermissionBadges();
        if (ConfigStorage.isCheckOnStartupEnabled(this)
                && System.currentTimeMillis() - lastUpdateCheckMs >= UPDATE_POLL_MS) {
            triggerOnlineUpdateCheck(false);
        }
    }

    @Override
    protected void onDestroy() {
        updateHandler.removeCallbacks(periodicUpdateRunnable);
        super.onDestroy();
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value,
            getResources().getDisplayMetrics()
        ));
    }

    private GradientDrawable box(String fillHex, String borderHex, int borderDp, int radiusDp) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(fillHex));
        gd.setCornerRadius(dp(radiusDp));
        if (borderDp > 0) {
            gd.setStroke(dp(borderDp), Color.parseColor(borderHex));
        }
        return gd;
    }

    private View buildMainScreen() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.parseColor("#0B0D13"));
        scroll.setFillViewport(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(18), dp(22), dp(18), dp(28));

        // HERO / HEADER COM CAPA OFICIAL E LOGO REDE DRAGON
        LinearLayout heroCard = new LinearLayout(this);
        heroCard.setOrientation(LinearLayout.VERTICAL);
        heroCard.setPadding(dp(14), dp(14), dp(14), dp(16));
        heroCard.setBackground(box("#101624", "#00C3FF", 2, 16));

        ImageView coverBanner = new ImageView(this);
        coverBanner.setImageResource(R.drawable.dragon_cover);
        coverBanner.setScaleType(ImageView.ScaleType.CENTER_CROP);
        coverBanner.setAdjustViewBounds(true);
        LinearLayout.LayoutParams coverLp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            dp(116)
        );
        coverLp.bottomMargin = dp(10);
        heroCard.addView(coverBanner, coverLp);

        LinearLayout titleRow = new LinearLayout(this);
        titleRow.setOrientation(LinearLayout.HORIZONTAL);
        titleRow.setGravity(Gravity.CENTER_VERTICAL);

        ImageView logoBadge = new ImageView(this);
        logoBadge.setImageResource(R.drawable.dragon_logo);
        logoBadge.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams logoLp = new LinearLayout.LayoutParams(dp(40), dp(40));
        logoLp.rightMargin = dp(10);
        titleRow.addView(logoBadge, logoLp);

        TextView title = new TextView(this);
        title.setText("DragonMacro Mobile APK v" + ConfigStorage.getAppVersionName(this));
        title.setTextColor(Color.parseColor("#F8FAFC"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 19);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        titleRow.addView(title);

        heroCard.addView(titleRow);

        TextView subtitle = new TextView(this);
        subtitle.setText(
            "Automação Anime Adventures & Roblox Mobile com Menu Popup Flutuante.\n"
            + "• Clique no botão flutuante 🐉 dentro do jogo para abrir o macro.\n"
            + "• Clique em 'Minimizar (Pausar p/ Jogar)' para pausar na hora e jogar livremente.\n"
            + "• Notificação automática e Auto-Update opcional quando sair update do Macro do AA ou do DragonMacro."
        );
        subtitle.setTextColor(Color.parseColor("#CBD5E1"));
        subtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        subtitle.setPadding(0, dp(6), 0, dp(12));
        heroCard.addView(subtitle);

        Button launchOverlayAndRobloxBtn = createButton(
            "🎮 Ativar Menu Popup e Abrir Roblox",
            "#EF4444",
            "#F87171",
            "#FFFFFF"
        );
        launchOverlayAndRobloxBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (startFloatingOverlay(FloatingMacroService.ACTION_SHOW_BUBBLE)) {
                    openRobloxApp();
                }
            }
        });
        heroCard.addView(launchOverlayAndRobloxBtn, marginParams(dp(4)));

        Button showPopupNowBtn = createButton(
            "🐉 Testar Menu Popup Flutuante Agora",
            "#16A34A",
            "#22C55E",
            "#FFFFFF"
        );
        showPopupNowBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startFloatingOverlay(FloatingMacroService.ACTION_SHOW_POPUP);
            }
        });
        heroCard.addView(showPopupNowBtn, marginParams(dp(8)));

        root.addView(heroCard);

        // CARD 1: PERMISSOES OBRIGATORIAS DO ANDROID
        LinearLayout permCard = new LinearLayout(this);
        permCard.setOrientation(LinearLayout.VERTICAL);
        permCard.setPadding(dp(16), dp(14), dp(16), dp(14));
        permCard.setBackground(box("#131722", "#334155", 1, 14));
        root.addView(permCard, marginParams(dp(14)));

        TextView permTitle = new TextView(this);
        permTitle.setText("1. Permissões do Sistema (Android)");
        permTitle.setTextColor(Color.parseColor("#F59E0B"));
        permTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        permTitle.setTypeface(Typeface.DEFAULT_BOLD);
        permCard.addView(permTitle);

        overlayStatusText = new TextView(this);
        overlayStatusText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        overlayStatusText.setPadding(0, dp(8), 0, dp(4));
        permCard.addView(overlayStatusText);

        overlayPermBtn = createButton(
            "Liberar Permissão de Sobreposição (Popup sobre o Jogo)",
            "#1E293B",
            "#475569",
            "#F8FAFC"
        );
        overlayPermBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent intent = new Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:" + getPackageName())
                );
                startActivity(intent);
            }
        });
        permCard.addView(overlayPermBtn);

        accessibilityStatusText = new TextView(this);
        accessibilityStatusText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        accessibilityStatusText.setPadding(0, dp(10), 0, dp(4));
        permCard.addView(accessibilityStatusText);

        accessibilityPermBtn = createButton(
            "Ativar Serviço de Acessibilidade (Toques e Joystick)",
            "#1E293B",
            "#475569",
            "#F8FAFC"
        );
        accessibilityPermBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent intent = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
                startActivity(intent);
            }
        });
        permCard.addView(accessibilityPermBtn);

        // CARD 2: CONFIGURACAO DO MACRO (MODO, ENTRADA, SLOTS 1-6)
        LinearLayout cfgCard = new LinearLayout(this);
        cfgCard.setOrientation(LinearLayout.VERTICAL);
        cfgCard.setPadding(dp(16), dp(14), dp(16), dp(14));
        cfgCard.setBackground(box("#131722", "#334155", 1, 14));
        root.addView(cfgCard, marginParams(dp(14)));

        TextView cfgTitle = new TextView(this);
        cfgTitle.setText("2. Modo de Jogo e Unidades (Slots 1–6)");
        cfgTitle.setTextColor(Color.parseColor("#F59E0B"));
        cfgTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        cfgTitle.setTypeface(Typeface.DEFAULT_BOLD);
        cfgCard.addView(cfgTitle);

        modeSelectBtn = createButton(
            "Modo Atual: " + ConfigStorage.getModeLabel(this) + " (Toque p/ mudar)",
            "#1E293B",
            "#64748B",
            "#F8FAFC"
        );
        modeSelectBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ConfigStorage.cycleMode(MainActivity.this);
                modeSelectBtn.setText("Modo Atual: " + ConfigStorage.getModeLabel(MainActivity.this) + " (Toque p/ mudar)");
            }
        });
        cfgCard.addView(modeSelectBtn, marginParams(dp(8)));

        entrySelectBtn = createButton(
            "Entrada: " + ConfigStorage.getEntryLabel(this) + " (Toque p/ mudar)",
            "#1E293B",
            "#64748B",
            "#F8FAFC"
        );
        entrySelectBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ConfigStorage.cycleEntry(MainActivity.this);
                entrySelectBtn.setText("Entrada: " + ConfigStorage.getEntryLabel(MainActivity.this) + " (Toque p/ mudar)");
            }
        });
        cfgCard.addView(entrySelectBtn, marginParams(dp(8)));

        TextView slotsHeader = new TextView(this);
        slotsHeader.setText("Slots da Barra Inferior ativos durante a partida:");
        slotsHeader.setTextColor(Color.parseColor("#CBD5E1"));
        slotsHeader.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        slotsHeader.setPadding(0, dp(10), 0, dp(4));
        cfgCard.addView(slotsHeader);

        LinearLayout slotsRow1 = new LinearLayout(this);
        slotsRow1.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout slotsRow2 = new LinearLayout(this);
        slotsRow2.setOrientation(LinearLayout.HORIZONTAL);

        for (int s = 1; s <= 6; s++) {
            final int slotNum = s;
            CheckBox cb = new CheckBox(this);
            cb.setText("Slot " + slotNum);
            cb.setTextColor(Color.parseColor("#F8FAFC"));
            cb.setChecked(ConfigStorage.isSlotEnabled(this, slotNum));
            cb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
                @Override
                public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                    ConfigStorage.setSlotEnabled(MainActivity.this, slotNum, isChecked);
                }
            });
            LinearLayout.LayoutParams cbLp = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.0f
            );
            if (s <= 3) {
                slotsRow1.addView(cb, cbLp);
            } else {
                slotsRow2.addView(cb, cbLp);
            }
        }
        cfgCard.addView(slotsRow1);
        cfgCard.addView(slotsRow2);

        CheckBox autoNextCb = new CheckBox(this);
        autoNextCb.setText("Avançar / Replay automático ao concluir a partida");
        autoNextCb.setTextColor(Color.parseColor("#E2E8F0"));
        autoNextCb.setChecked(ConfigStorage.isAutoNextEnabled(this));
        autoNextCb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                ConfigStorage.setAutoNextEnabled(MainActivity.this, isChecked);
            }
        });
        cfgCard.addView(autoNextCb, marginParams(dp(6)));

        // CARD 3: AUTO-UPDATE, NOTIFICACAO DE UPDATE DO MACRO AA & WEBHOOK
        LinearLayout extraCard = new LinearLayout(this);
        extraCard.setOrientation(LinearLayout.VERTICAL);
        extraCard.setPadding(dp(16), dp(14), dp(16), dp(14));
        extraCard.setBackground(box("#131722", "#334155", 1, 14));
        root.addView(extraCard, marginParams(dp(14)));

        TextView extraTitle = new TextView(this);
        extraTitle.setText("3. Atualizações Automáticas, Notificações AA & Webhook");
        extraTitle.setTextColor(Color.parseColor("#F59E0B"));
        extraTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        extraTitle.setTypeface(Typeface.DEFAULT_BOLD);
        extraCard.addView(extraTitle);

        CheckBox checkStartupCb = new CheckBox(this);
        checkStartupCb.setText("Verificar atualizações automaticamente ao abrir o app");
        checkStartupCb.setTextColor(Color.parseColor("#F8FAFC"));
        checkStartupCb.setChecked(ConfigStorage.isCheckOnStartupEnabled(this));
        checkStartupCb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                ConfigStorage.setCheckOnStartupEnabled(MainActivity.this, isChecked);
            }
        });
        extraCard.addView(checkStartupCb, marginParams(dp(6)));

        CheckBox notifyAaCb = new CheckBox(this);
        notifyAaCb.setText("🔔 Mostrar notificação no celular quando lançar update do Macro do AA");
        notifyAaCb.setTextColor(Color.parseColor("#F8FAFC"));
        notifyAaCb.setChecked(ConfigStorage.isNotifyAaUpdatesEnabled(this));
        notifyAaCb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                ConfigStorage.setNotifyAaUpdatesEnabled(MainActivity.this, isChecked);
            }
        });
        extraCard.addView(notifyAaCb, marginParams(dp(4)));

        CheckBox autoAaCb = new CheckBox(this);
        autoAaCb.setText("⚡ Atualizar dados do Macro do AA sozinho (Auto-Update mantendo minhas opções)");
        autoAaCb.setTextColor(Color.parseColor("#F8FAFC"));
        autoAaCb.setChecked(ConfigStorage.isAutoUpdateAaDataEnabled(this));
        autoAaCb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                ConfigStorage.setAutoUpdateAaDataEnabled(MainActivity.this, isChecked);
            }
        });
        extraCard.addView(autoAaCb, marginParams(dp(4)));

        CheckBox autoApkCb = new CheckBox(this);
        autoApkCb.setText("🚀 Atualizar nosso DragonMacro APK sozinho quando lançarmos nova versão");
        autoApkCb.setTextColor(Color.parseColor("#F8FAFC"));
        autoApkCb.setChecked(ConfigStorage.isAutoUpdateApkEnabled(this));
        autoApkCb.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                ConfigStorage.setAutoUpdateApkEnabled(MainActivity.this, isChecked);
            }
        });
        extraCard.addView(autoApkCb, marginParams(dp(4)));

        updaterStatusText = new TextView(this);
        updaterStatusText.setText(
            "• App APK: v" + ConfigStorage.getAppVersionName(this)
            + "\n• Dados Macro AA: " + ConfigStorage.getAaDataVersion(this)
            + " (Rev #" + ConfigStorage.getCoordRevision(this) + " • Config do jogador protegida)"
        );
        updaterStatusText.setTextColor(Color.parseColor("#94A3B8"));
        updaterStatusText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        updaterStatusText.setPadding(0, dp(8), 0, dp(4));
        extraCard.addView(updaterStatusText);

        Button checkUpdatesNowBtn = createButton(
            "🔍 Verificar Updates Online Agora (DragonMacro + Macro AA)",
            "#1E293B",
            "#38BDF8",
            "#F8FAFC"
        );
        checkUpdatesNowBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (manifestUrlInput != null) {
                    ConfigStorage.setManifestUrl(MainActivity.this, manifestUrlInput.getText().toString());
                }
                triggerOnlineUpdateCheck(true);
            }
        });
        extraCard.addView(checkUpdatesNowBtn, marginParams(dp(6)));

        installApkUpdateBtn = createButton(
            "⬇️ Baixar e Instalar Nova Versão do DragonMacro.apk",
            "#16A34A",
            "#22C55E",
            "#FFFFFF"
        );
        installApkUpdateBtn.setVisibility(View.GONE);
        installApkUpdateBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String url = ConfigStorage.getLatestApkDownloadUrl(MainActivity.this);
                UpdateManager.downloadAndInstallApkAsync(MainActivity.this, url);
            }
        });
        extraCard.addView(installApkUpdateBtn, marginParams(dp(6)));

        manifestUrlInput = new EditText(this);
        manifestUrlInput.setHint("URL do Manifesto de Update (DragonMacro / GitHub)");
        manifestUrlInput.setHintTextColor(Color.parseColor("#64748B"));
        manifestUrlInput.setTextColor(Color.parseColor("#CBD5E1"));
        manifestUrlInput.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        manifestUrlInput.setText(ConfigStorage.getManifestUrl(this));
        manifestUrlInput.setPadding(dp(10), dp(8), dp(10), dp(8));
        manifestUrlInput.setBackground(box("#0B0D13", "#334155", 1, 8));
        extraCard.addView(manifestUrlInput, marginParams(dp(10)));

        webhookInput = new EditText(this);
        webhookInput.setHint("URL do Webhook DragonTalk ou Discord (opcional)");
        webhookInput.setHintTextColor(Color.parseColor("#64748B"));
        webhookInput.setTextColor(Color.parseColor("#F8FAFC"));
        webhookInput.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        webhookInput.setText(ConfigStorage.getWebhookUrl(this));
        webhookInput.setPadding(dp(10), dp(8), dp(10), dp(8));
        webhookInput.setBackground(box("#0B0D13", "#334155", 1, 8));
        extraCard.addView(webhookInput, marginParams(dp(8)));

        Button saveWebhookBtn = createButton(
            "Salvar Webhook & URL de Update",
            "#1E293B",
            "#475569",
            "#F8FAFC"
        );
        saveWebhookBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ConfigStorage.setWebhookUrl(MainActivity.this, webhookInput.getText().toString());
                ConfigStorage.setManifestUrl(MainActivity.this, manifestUrlInput.getText().toString());
                Toast.makeText(MainActivity.this, "Configurações salvas com sucesso!", Toast.LENGTH_SHORT).show();
            }
        });
        extraCard.addView(saveWebhookBtn, marginParams(dp(6)));

        scroll.addView(root);
        return scroll;
    }

    private void triggerOnlineUpdateCheck(boolean manual) {
        lastUpdateCheckMs = System.currentTimeMillis();
        if (updaterStatusText != null) {
            updaterStatusText.setText("Consultando servidor de updates (DragonMacro & Macro AA)...");
        }
        UpdateManager.checkUpdatesAsync(this, manual, new UpdateManager.UpdateCallback() {
            @Override
            public void onResult(
                boolean hasAppUpdate,
                String remoteAppVersion,
                boolean hasAaUpdate,
                String remoteAaVersion,
                boolean autoAppliedAa,
                String summaryText
            ) {
                if (updaterStatusText != null) {
                    updaterStatusText.setText(summaryText);
                }
                if (installApkUpdateBtn != null) {
                    installApkUpdateBtn.setVisibility(hasAppUpdate ? View.VISIBLE : View.GONE);
                    if (hasAppUpdate) {
                        installApkUpdateBtn.setText(
                            "⬇️ Baixar e Instalar DragonMacro v" + remoteAppVersion + " (.APK)"
                        );
                    }
                }
            }
        });
    }

    private LinearLayout.LayoutParams marginParams(int topMarginPx) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        );
        lp.topMargin = topMarginPx;
        return lp;
    }

    private Button createButton(String text, String fillHex, String borderHex, String textHex) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(text);
        b.setTextColor(Color.parseColor(textHex));
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(12), dp(10), dp(12), dp(10));
        b.setBackground(box(fillHex, borderHex, 1, 10));
        return b;
    }

    private void refreshPermissionBadges() {
        boolean hasOverlay = Settings.canDrawOverlays(this);
        if (overlayStatusText != null) {
            if (hasOverlay) {
                overlayStatusText.setText("✅ Permissão de Sobreposição (Menu Popup Flutuante): ATIVA");
                overlayStatusText.setTextColor(Color.parseColor("#22C55E"));
            } else {
                overlayStatusText.setText("⚠️ Permissão de Sobreposição: PENDENTE (necessária para exibir o popup sobre o jogo)");
                overlayStatusText.setTextColor(Color.parseColor("#F59E0B"));
            }
        }

        boolean hasAcc = DragonAccessibilityService.isServiceConnected();
        if (accessibilityStatusText != null) {
            if (hasAcc) {
                accessibilityStatusText.setText("✅ Serviço de Acessibilidade (Toques e Joystick): CONECTADO");
                accessibilityStatusText.setTextColor(Color.parseColor("#22C55E"));
            } else {
                accessibilityStatusText.setText("⚠️ Serviço de Acessibilidade: DESATIVADO (ative para o macro clicar no jogo)");
                accessibilityStatusText.setTextColor(Color.parseColor("#F59E0B"));
            }
        }
    }

    private boolean startFloatingOverlay(String action) {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(
                this,
                "Autorize 'Sobrepor a outros apps' para abrir o Menu Popup sobre o jogo.",
                Toast.LENGTH_LONG
            ).show();
            Intent intent = new Intent(
                Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:" + getPackageName())
            );
            startActivity(intent);
            return false;
        }
        Intent svc = new Intent(this, FloatingMacroService.class);
        svc.setAction(action);
        try {
            startService(svc);
        } catch (Throwable t1) {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startForegroundService(svc);
                }
            } catch (Throwable ignored) {}
        }
        return true;
    }

    private void openRobloxApp() {
        PackageManager pm = getPackageManager();
        Intent launch = pm != null ? pm.getLaunchIntentForPackage("com.roblox.client") : null;
        if (launch != null) {
            launch.setAction(Intent.ACTION_MAIN);
            launch.addCategory(Intent.CATEGORY_LAUNCHER);
            launch.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
            startActivity(launch);
        } else {
            Toast.makeText(
                this,
                "Menu Flutuante ativado! Abra o Roblox Mobile para usar o popup dentro do jogo.",
                Toast.LENGTH_LONG
            ).show();
        }
    }
}
