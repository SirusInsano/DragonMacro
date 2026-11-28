package com.rededragon.dragonmacro;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.IBinder;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class FloatingMacroService extends Service implements MobileMacroEngine.StatusListener {

    public static final String ACTION_SHOW_BUBBLE = "com.rededragon.dragonmacro.SHOW_BUBBLE";
    public static final String ACTION_SHOW_POPUP = "com.rededragon.dragonmacro.SHOW_POPUP";
    public static final String ACTION_MINIMIZE_PAUSE = "com.rededragon.dragonmacro.MINIMIZE_PAUSE";
    public static final String ACTION_CLOSE_OVERLAY = "com.rededragon.dragonmacro.CLOSE_OVERLAY";

    private static final String CHANNEL_ID = "dragon_macro_overlay_channel";
    private static final int NOTIF_ID = 1001;

    private WindowManager windowManager;
    private WindowManager.LayoutParams overlayParams;
    private LinearLayout rootContainer;
    private LinearLayout bubbleLayout;
    private LinearLayout popupCardLayout;

    private TextView bubbleText;
    private TextView statusBadge;
    private TextView updateBannerLabel;
    private TextView stepLabel;
    private TextView scoreLabel;
    private Button modeBtn;
    private Button entryBtn;
    private Button startResumeBtn;
    private Button minimizePauseBtn;

    private boolean expanded = false;

    private long lastWorkerReviveMs = 0L;
    private int workerRevivesInWindow = 0;

    @Override
    public void onCreate() {
        super.onCreate();
        startOverlayForegroundNotification();
        windowManager = (WindowManager) getSystemService(WINDOW_SERVICE);
        buildFloatingViews();
        MobileMacroEngine.getInstance().setListener(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(this, "Ative a Permissão de Sobreposição para exibir o Menu Popup no jogo.", Toast.LENGTH_LONG).show();
            stopSelf();
            return START_NOT_STICKY;
        }
        ensureAttached();

        String action = intent != null ? intent.getAction() : null;
        if (ACTION_CLOSE_OVERLAY.equals(action)) {
            MobileMacroEngine.getInstance().stop();
            stopSelf();
            return START_NOT_STICKY;
        } else if (ACTION_MINIMIZE_PAUSE.equals(action)) {
            minimizeAndPauseForPlayer();
        } else if (ACTION_SHOW_POPUP.equals(action)) {
            setExpandedState(true);
        } else if (ACTION_SHOW_BUBBLE.equals(action)) {
            setExpandedState(false);
        }
        refreshUiLabels();
        return START_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onDestroy() {
        MobileMacroEngine.getInstance().setListener(null);
        if (windowManager != null && rootContainer != null && rootContainer.getParent() != null) {
            try {
                windowManager.removeView(rootContainer);
            } catch (Throwable ignored) {}
        }
        super.onDestroy();
    }

    private void startOverlayForegroundNotification() {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && nm != null) {
            NotificationChannel chan = new NotificationChannel(
                CHANNEL_ID,
                "DragonMacro Menu Flutuante",
                NotificationManager.IMPORTANCE_LOW
            );
            chan.setDescription("Mantém o menu popup flutuante ativo sobre o Roblox Mobile.");
            nm.createNotificationChannel(chan);
        }

        Intent openIntent = new Intent(this, MainActivity.class);
        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            piFlags |= PendingIntent.FLAG_IMMUTABLE;
        }
        PendingIntent pi = PendingIntent.getActivity(this, 0, openIntent, piFlags);

        Notification.Builder nb = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            ? new Notification.Builder(this, CHANNEL_ID)
            : new Notification.Builder(this);

        Notification notif = nb
            .setContentTitle("DragonMacro Mobile Ativo")
            .setContentText("Toque no botão flutuante dentro do jogo para abrir ou minimizar/pausar.")
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setContentIntent(pi)
            .setOngoing(true)
            .build();

        try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                startForeground(NOTIF_ID, notif);
            }
        } catch (Throwable ignored) {
            // Se o Android restringir FGS, a janela SYSTEM_ALERT_WINDOW continua funcionando sem crashar
        }
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value,
            getResources().getDisplayMetrics()
        ));
    }

    private GradientDrawable roundedBox(int fillColor, int strokeColor, int strokeDp, int radiusDp) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fillColor);
        gd.setCornerRadius(dp(radiusDp));
        if (strokeDp > 0) {
            gd.setStroke(dp(strokeDp), strokeColor);
        }
        return gd;
    }

    private void buildFloatingViews() {
        int overlayType = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
            : WindowManager.LayoutParams.TYPE_PHONE;

        overlayParams = new WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            overlayType,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        );
        overlayParams.gravity = Gravity.TOP | Gravity.START;
        overlayParams.x = dp(260);
        overlayParams.y = dp(4);

        rootContainer = new LinearLayout(this);
        rootContainer.setOrientation(LinearLayout.VERTICAL);

        // 1. PÍLULA MINIMIZADA COM LOGO REDE DRAGON ("Dragon • Abrir Macro")
        bubbleLayout = new LinearLayout(this);
        bubbleLayout.setOrientation(LinearLayout.HORIZONTAL);
        bubbleLayout.setGravity(Gravity.CENTER_VERTICAL);
        bubbleLayout.setPadding(dp(10), dp(7), dp(14), dp(7));
        bubbleLayout.setBackground(roundedBox(
            Color.parseColor("#EC0D1320"),
            Color.parseColor("#00C3FF"),
            2,
            24
        ));

        ImageView bubbleLogo = new ImageView(this);
        bubbleLogo.setImageResource(R.drawable.dragon_logo);
        bubbleLogo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams bLogoLp = new LinearLayout.LayoutParams(dp(24), dp(24));
        bLogoLp.rightMargin = dp(7);
        bubbleLayout.addView(bubbleLogo, bLogoLp);

        bubbleText = new TextView(this);
        bubbleText.setText("Dragon • Abrir Macro");
        bubbleText.setTextColor(Color.parseColor("#F8FAFC"));
        bubbleText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        bubbleText.setTypeface(Typeface.DEFAULT_BOLD);
        bubbleLayout.addView(bubbleText);

        attachDragAndTapListener(bubbleLayout, new Runnable() {
            @Override
            public void run() {
                // Se o macro estiver rodando quando o jogador tocar na pilula, pausa na hora para nao clicar por cima do menu!
                MobileMacroEngine engine = MobileMacroEngine.getInstance();
                if (engine.isRunning() && !engine.isPaused() && engine.isWorkerAlive()) {
                    engine.pause();
                }
                setExpandedState(true);
            }
        });

        // 2. MENU POPUP SIMPLES SOBRE O JOGO COM CAPA E LOGO
        popupCardLayout = new LinearLayout(this);
        popupCardLayout.setOrientation(LinearLayout.VERTICAL);
        popupCardLayout.setPadding(dp(14), dp(12), dp(14), dp(12));
        popupCardLayout.setBackground(roundedBox(
            Color.parseColor("#F40D1320"),
            Color.parseColor("#00C3FF"),
            2,
            16
        ));
        popupCardLayout.setVisibility(View.GONE);

        // Mini Capa Oficial no Topo do Popup
        ImageView popupCover = new ImageView(this);
        popupCover.setImageResource(R.drawable.dragon_cover);
        popupCover.setScaleType(ImageView.ScaleType.CENTER_CROP);
        popupCover.setAdjustViewBounds(true);
        LinearLayout.LayoutParams pCoverLp = new LinearLayout.LayoutParams(
            dp(250),
            dp(54)
        );
        pCoverLp.bottomMargin = dp(8);
        attachDragAndTapListener(popupCover, null);
        popupCardLayout.addView(popupCover, pCoverLp);

        // Cabecalho arrastavel do Popup
        LinearLayout headerRow = new LinearLayout(this);
        headerRow.setOrientation(LinearLayout.HORIZONTAL);
        headerRow.setGravity(Gravity.CENTER_VERTICAL);

        ImageView headerLogo = new ImageView(this);
        headerLogo.setImageResource(R.drawable.dragon_logo);
        headerLogo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams hLogoLp = new LinearLayout.LayoutParams(dp(22), dp(22));
        hLogoLp.rightMargin = dp(6);
        headerRow.addView(headerLogo, hLogoLp);

        TextView titleView = new TextView(this);
        titleView.setText("DragonMacro");
        titleView.setTextColor(Color.parseColor("#F8FAFC"));
        titleView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        titleView.setTypeface(Typeface.DEFAULT_BOLD);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(
            0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.0f
        );
        headerRow.addView(titleView, titleLp);

        statusBadge = new TextView(this);
        statusBadge.setText("PRONTO");
        statusBadge.setTextColor(Color.parseColor("#F8FAFC"));
        statusBadge.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        statusBadge.setTypeface(Typeface.DEFAULT_BOLD);
        statusBadge.setPadding(dp(8), dp(3), dp(8), dp(3));
        statusBadge.setBackground(roundedBox(
            Color.parseColor("#334155"),
            Color.parseColor("#64748B"),
            1,
            10
        ));
        headerRow.addView(statusBadge);

        attachDragAndTapListener(headerRow, null);
        popupCardLayout.addView(headerRow);

        // Banner de notificacao de Update do Macro AA / DragonMacro dentro do Popup
        updateBannerLabel = new TextView(this);
        updateBannerLabel.setTextColor(Color.parseColor("#38BDF8"));
        updateBannerLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        updateBannerLabel.setTypeface(Typeface.DEFAULT_BOLD);
        updateBannerLabel.setPadding(0, dp(4), 0, 0);
        updateBannerLabel.setVisibility(View.GONE);
        popupCardLayout.addView(updateBannerLabel);

        // Status da etapa atual + Placar
        stepLabel = new TextView(this);
        stepLabel.setText("Toque em Iniciar quando entrar no jogo");
        stepLabel.setTextColor(Color.parseColor("#CBD5E1"));
        stepLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        stepLabel.setPadding(0, dp(6), 0, dp(2));
        popupCardLayout.addView(stepLabel);

        scoreLabel = new TextView(this);
        scoreLabel.setText("Ciclos: 0  •  Vitórias: 0");
        scoreLabel.setTextColor(Color.parseColor("#F59E0B"));
        scoreLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        scoreLabel.setTypeface(Typeface.DEFAULT_BOLD);
        scoreLabel.setPadding(0, 0, 0, dp(8));
        popupCardLayout.addView(scoreLabel);

        // Botao seletor de Modo (toque para alternar)
        modeBtn = createPopupButton(
            "Modo: " + ConfigStorage.getModeLabel(this),
            "#1E293B",
            "#475569",
            "#F8FAFC"
        );
        modeBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ConfigStorage.cycleMode(FloatingMacroService.this);
                refreshUiLabels();
            }
        });
        popupCardLayout.addView(modeBtn, buttonParams());

        // Botao seletor de Entrada (Buscar Partida / Jogar Aqui)
        entryBtn = createPopupButton(
            "Entrada: " + ConfigStorage.getEntryLabel(this),
            "#1E293B",
            "#475569",
            "#E2E8F0"
        );
        entryBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ConfigStorage.cycleEntry(FloatingMacroService.this);
                refreshUiLabels();
            }
        });
        popupCardLayout.addView(entryBtn, buttonParams());

        // Botao Principal: ▶ Iniciar Macro / ▶ Retomar Macro
        startResumeBtn = createPopupButton(
            "▶ Iniciar Macro",
            "#16A34A",
            "#22C55E",
            "#FFFFFF"
        );
        startResumeBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (!DragonAccessibilityService.isServiceConnected()) {
                    Toast.makeText(
                        FloatingMacroService.this,
                        "Ative o serviço 'DragonMacro • Automação Mobile' na Acessibilidade para executar toques no jogo!",
                        Toast.LENGTH_LONG
                    ).show();
                    Intent acc = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
                    acc.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(acc);
                    return;
                }
                MobileMacroEngine engine = MobileMacroEngine.getInstance();
                if (engine.isRunning() && !engine.isPaused() && engine.isWorkerAlive()) {
                    engine.pause();
                    refreshUiLabels();
                } else {
                    // Ao iniciar ou retomar o macro, recolhe o menu grande para a pilula compacta no topo
                    // para que a janela do popup NUNCA fique na frente dos cliques do jogo!
                    setExpandedState(false);
                    engine.start(FloatingMacroService.this);
                    Toast.makeText(
                        FloatingMacroService.this,
                        "Macro rodando! Toque na pílula Dragon no topo para pausar ou abrir o menu.",
                        Toast.LENGTH_SHORT
                    ).show();
                }
            }
        });
        popupCardLayout.addView(startResumeBtn, buttonParams());

        // Botao pedido pelo usuario: — Minimizar (Pausar p/ Jogar)
        minimizePauseBtn = createPopupButton(
            "— Minimizar (Pausar p/ Jogar)",
            "#D97706",
            "#F59E0B",
            "#FFFFFF"
        );
        minimizePauseBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                minimizeAndPauseForPlayer();
            }
        });
        popupCardLayout.addView(minimizePauseBtn, buttonParams());

        // Linha inferior: ⏹ Parar  |  ✕ Fechar
        LinearLayout bottomRow = new LinearLayout(this);
        bottomRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rowLp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        );
        rowLp.topMargin = dp(4);

        Button stopBtn = createPopupButton("⏹ Parar", "#334155", "#64748B", "#F8FAFC");
        LinearLayout.LayoutParams halfLeft = new LinearLayout.LayoutParams(
            0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.0f
        );
        halfLeft.rightMargin = dp(4);
        stopBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                MobileMacroEngine.getInstance().stop();
                refreshUiLabels();
            }
        });
        bottomRow.addView(stopBtn, halfLeft);

        Button closeBtn = createPopupButton("✕ Fechar", "#991B1B", "#EF4444", "#FFFFFF");
        LinearLayout.LayoutParams halfRight = new LinearLayout.LayoutParams(
            0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.0f
        );
        halfRight.leftMargin = dp(4);
        closeBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                MobileMacroEngine.getInstance().stop();
                stopSelf();
            }
        });
        bottomRow.addView(closeBtn, halfRight);

        popupCardLayout.addView(bottomRow, rowLp);

        rootContainer.addView(bubbleLayout);
        rootContainer.addView(popupCardLayout);
    }

    private LinearLayout.LayoutParams buttonParams() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
            dp(250),
            LinearLayout.LayoutParams.WRAP_CONTENT
        );
        lp.topMargin = dp(5);
        return lp;
    }

    private Button createPopupButton(String text, String bgHex, String borderHex, String textHex) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(text);
        b.setTextColor(Color.parseColor(textHex));
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setPadding(dp(10), dp(7), dp(10), dp(7));
        b.setMinHeight(dp(36));
        b.setMinimumHeight(dp(36));
        b.setBackground(roundedBox(
            Color.parseColor(bgHex),
            Color.parseColor(borderHex),
            1,
            10
        ));
        return b;
    }

    private void attachDragAndTapListener(View handleView, final Runnable onSingleTap) {
        handleView.setOnTouchListener(new View.OnTouchListener() {
            private int initialX;
            private int initialY;
            private float downRawX;
            private float downRawY;
            private boolean moved;

            @Override
            public boolean onTouch(View v, MotionEvent event) {
                switch (event.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        initialX = overlayParams.x;
                        initialY = overlayParams.y;
                        downRawX = event.getRawX();
                        downRawY = event.getRawY();
                        moved = false;
                        return true;

                    case MotionEvent.ACTION_MOVE:
                        int dx = Math.round(event.getRawX() - downRawX);
                        int dy = Math.round(event.getRawY() - downRawY);
                        if (Math.abs(dx) > dp(6) || Math.abs(dy) > dp(6)) {
                            moved = true;
                        }
                        overlayParams.x = Math.max(0, initialX + dx);
                        overlayParams.y = Math.max(0, initialY + dy);
                        if (windowManager != null && rootContainer.getParent() != null) {
                            try {
                                windowManager.updateViewLayout(rootContainer, overlayParams);
                            } catch (Throwable ignored) {}
                        }
                        return true;

                    case MotionEvent.ACTION_UP:
                        if (!moved && onSingleTap != null) {
                            onSingleTap.run();
                        }
                        return true;
                }
                return false;
            }
        });
    }

    private void ensureAttached() {
        if (windowManager != null && rootContainer != null && rootContainer.getParent() == null) {
            try {
                windowManager.addView(rootContainer, overlayParams);
            } catch (Throwable ignored) {}
        }
    }

    private void setExpandedState(boolean expand) {
        this.expanded = expand;
        if (bubbleLayout != null && popupCardLayout != null) {
            bubbleLayout.setVisibility(expand ? View.GONE : View.VISIBLE);
            popupCardLayout.setVisibility(expand ? View.VISIBLE : View.GONE);
            if (windowManager != null && rootContainer.getParent() != null) {
                try {
                    windowManager.updateViewLayout(rootContainer, overlayParams);
                } catch (Throwable ignored) {}
            }
        }
        refreshUiLabels();
    }

    /**
     * Minimiza o popup e pausa imediatamente o macro para que o jogador possa jogar normalmente.
     */
    private void minimizeAndPauseForPlayer() {
        MobileMacroEngine engine = MobileMacroEngine.getInstance();
        if (engine.isRunning()) {
            engine.pause();
        } else {
            DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
            if (svc != null) {
                svc.setGesturesBlocked(true);
            }
        }
        setExpandedState(false);
        Toast.makeText(
            this,
            "Macro pausado • Controle livre para jogar! Toque em 🐉 para reabrir.",
            Toast.LENGTH_SHORT
        ).show();
    }

    private void refreshUiLabels() {
        MobileMacroEngine engine = MobileMacroEngine.getInstance();
        boolean running = engine.isRunning();
        boolean paused = engine.isPaused();

        if (modeBtn != null) {
            modeBtn.setText("Modo: " + ConfigStorage.getModeLabel(this));
        }
        if (entryBtn != null) {
            entryBtn.setText("Entrada: " + ConfigStorage.getEntryLabel(this));
        }
        if (stepLabel != null) {
            stepLabel.setText(engine.getCurrentStep());
        }
        if (scoreLabel != null) {
            scoreLabel.setText("Ciclos: " + engine.getRunsCount() + "  •  Vitórias: " + engine.getWinsCount());
        }
        if (updateBannerLabel != null) {
            String banner = ConfigStorage.getPendingUpdateBanner(this);
            if (banner != null && !banner.isEmpty()) {
                updateBannerLabel.setText(banner);
                updateBannerLabel.setVisibility(View.VISIBLE);
            } else {
                updateBannerLabel.setVisibility(View.GONE);
            }
        }

        if (running && !engine.isWorkerAlive()) {
            if (statusBadge != null) {
                statusBadge.setText("ERRO • TOQUE PLAY");
                statusBadge.setBackground(roundedBox(
                    Color.parseColor("#7F1D1D"),
                    Color.parseColor("#EF4444"),
                    1,
                    10
                ));
            }
            if (bubbleText != null) {
                bubbleText.setText("🐉 ERRO • Toque para reiniciar");
            }
            if (startResumeBtn != null) {
                startResumeBtn.setText("▶ Reiniciar Macro");
            }
        } else if (running && !paused) {
            if (statusBadge != null) {
                statusBadge.setText("RODANDO");
                statusBadge.setBackground(roundedBox(
                    Color.parseColor("#166534"),
                    Color.parseColor("#22C55E"),
                    1,
                    10
                ));
            }
            if (bubbleText != null) {
                bubbleText.setText("🐉 Rodando • Abrir Menu");
            }
            if (startResumeBtn != null) {
                startResumeBtn.setText("⏸ Pausar Macro");
                startResumeBtn.setBackground(roundedBox(
                    Color.parseColor("#B45309"),
                    Color.parseColor("#F59E0B"),
                    1,
                    10
                ));
            }
        } else if (running && paused) {
            if (statusBadge != null) {
                statusBadge.setText("PAUSADO (LIVRE)");
                statusBadge.setBackground(roundedBox(
                    Color.parseColor("#92400E"),
                    Color.parseColor("#F59E0B"),
                    1,
                    10
                ));
            }
            if (bubbleText != null) {
                bubbleText.setText("🐉 Pausado (Livre) • Abrir");
            }
            if (startResumeBtn != null) {
                startResumeBtn.setText("▶ Retomar Macro");
                startResumeBtn.setBackground(roundedBox(
                    Color.parseColor("#16A34A"),
                    Color.parseColor("#22C55E"),
                    1,
                    10
                ));
            }
        } else {
            if (statusBadge != null) {
                statusBadge.setText("PRONTO");
                statusBadge.setBackground(roundedBox(
                    Color.parseColor("#334155"),
                    Color.parseColor("#64748B"),
                    1,
                    10
                ));
            }
            if (bubbleText != null) {
                bubbleText.setText("🐉 Dragon • Abrir Macro");
            }
            if (startResumeBtn != null) {
                startResumeBtn.setText("▶ Iniciar Macro");
                startResumeBtn.setBackground(roundedBox(
                    Color.parseColor("#16A34A"),
                    Color.parseColor("#22C55E"),
                    1,
                    10
                ));
            }
        }
    }

    @Override
    public void onStatusChanged(boolean running, boolean paused, String stepText, int runs, int wins) {
        // Worker morta com estado "rodando" e o travamento silencioso do botao Play.
        // Revive sozinho, com teto de 3 tentativas por janela de 30s para nao girar em loop.
        if (running && !paused) {
            MobileMacroEngine engine = MobileMacroEngine.getInstance();
            if (!engine.isWorkerAlive()) {
                long now = System.currentTimeMillis();
                if (now - lastWorkerReviveMs > 30_000L) {
                    lastWorkerReviveMs = now;
                    workerRevivesInWindow = 0;
                }
                if (workerRevivesInWindow < 3) {
                    workerRevivesInWindow++;
                    engine.start(this);
                }
            }
        }
        refreshUiLabels();
    }
}
