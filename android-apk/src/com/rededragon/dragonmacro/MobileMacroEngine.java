package com.rededragon.dragonmacro;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public class MobileMacroEngine {

    public interface StatusListener {
        void onStatusChanged(boolean running, boolean paused, String stepText, int runs, int wins);
    }

    // =========================================================================
    // Coordenadas REAIS 800x600 calibradas no Roblox Mobile / Emulador (UPD 21.5)
    // =========================================================================
    // Botoes da Barra Lateral Esquerda (Lobby)
    private static final int[] BTN_LEFT_JOGAR = new int[] { 87, 305 };
    private static final int[] BTN_LEFT_MASMORRA = new int[] { 41, 415 };

    // Botoes da Barra Lateral Direita (Lobby)
    private static final int[] BTN_RIGHT_AREAS = new int[] { 765, 474 };

    // Cards dentro do popup "Jogar -> Where do you want to Play?"
    private static final int[] BTN_JOGAR_EVENTO_VERAO = new int[] { 271, 330 };
    private static final int[] BTN_JOGAR_MISTY_VILLAGE = new int[] { 401, 330 };
    private static final int[] BTN_JOGAR_REGULAR_STAGES = new int[] { 531, 330 };

    // Botao dentro do popup "Masmorra -> Corrida de Masmorra"
    private static final int[] BTN_ENTRAR_MASMORRA = new int[] { 400, 389 };

    // Cards dentro do popup "Areas (Clique para Teletransportar)"
    private static final int[] BTN_AREAS_CASTELO_INFINITO = new int[] { 305, 340 };
    private static final int[] BTN_AREAS_AREA_DE_JOGO = new int[] { 496, 340 };
    private static final int[] BTN_AREAS_DESAFIOS = new int[] { 305, 420 };
    private static final int[] BTN_AREAS_INCURSOES_RAID = new int[] { 496, 420 };

    // Popup de Entrada no Pod ("Entrar no sistema de busca de partidas?")
    private static final int[] BTN_POD_JOGUE_AQUI = new int[] { 336, 330 };
    private static final int[] BTN_POD_ENCONTRAR_PARTIDA = new int[] { 465, 330 };

    // Popup "Abrir Portal? (Summer Hunt)"
    private static final int[] BTN_PORTAL_ABRIR = new int[] { 254, 353 };

    // Botao verde "Comecar" dentro do Pod aberto (acima do vermelho Cancelar)
    private static final int[] BTN_POD_COMECAR = new int[] { 401, 466 };

    // Dialogo "Desconectado (Erro 277/278)" -> Botao branco "Reconectar"
    private static final int[] BTN_RECONECTAR = new int[] { 493, 388 };

    // Botoes dentro da Partida (Stage)
    private static final int[] BTN_VOTE_YES = new int[] { 408, 134 };
    private static final int[] BTN_CARD_LEFT = new int[] { 245, 315 };
    private static final int[] BTN_NEXT_STAGE = new int[] { 340, 442 };

    // Slots 1 a 6 na barra inferior do Roblox Mobile (y=535)
    private static final int[][] UNIT_SLOTS = new int[][] {
        { 252, 535 },
        { 310, 535 },
        { 368, 535 },
        { 426, 535 },
        { 484, 535 },
        { 542, 535 }
    };

    // Pontos taticos de posicionamento e upgrade no centro do mapa
    private static final int[][] PLACE_GRID = new int[][] {
        { 400, 295 },
        { 435, 295 },
        { 365, 295 },
        { 400, 330 },
        { 435, 330 },
        { 365, 330 }
    };

    private static final MobileMacroEngine INSTANCE = new MobileMacroEngine();

    public static MobileMacroEngine getInstance() {
        return INSTANCE;
    }

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private volatile boolean running = false;
    private volatile boolean paused = false;
    private volatile String currentStep = "Pronto para iniciar";
    private volatile int runsCount = 0;
    private volatile int winsCount = 0;
    private Thread workerThread;
    private StatusListener listener;

    // Watchdog de tela travada / captcha de verificacao humana
    private long lastSignature = 0L;
    private long stallSinceMs = 0L;
    private volatile boolean attentionPaused = false;
    private volatile long lastCaptchaAlertMs = 0L;

    // Captcha auto-solve (OCR no aparelho + teclado IME)
    private int captchaAttempts = 0;
    private int captchaFailedRounds = 0;
    private String captchaLastCode = "";
    private long captchaCooldownUntilMs = 0L;
    private long nextOcrAllowedMs = 0L;
    private long transitionUntilMs = 0L;
    private long nextMenuScanMs = 0L;
    private CaptchaOcr.ScreenText lastMenuText = null;
    private long lastMenuTextMs = 0L;
    private static final int[] CAPTCHA_FIELD_FALLBACK = new int[] { 400, 300 };
    private static final int[] CAPTCHA_VERIFY_FALLBACK = new int[] { 400, 380 };
    private static final long OCR_RATE_LIMIT_MS = 2500L;
    private static final long TRANSITION_GRACE_MS = 5000L;

    private MobileMacroEngine() {}

    public void setListener(StatusListener listener) {
        this.listener = listener;
        notifyListener();
    }

    public boolean isRunning() {
        return running;
    }

    public boolean isPaused() {
        return paused;
    }

    /** True somente se ha um tick real acontecendo — usado pelo botao Play do overlay. */
    public boolean isWorkerAlive() {
        Thread t = workerThread;
        return t != null && t.isAlive();
    }

    public String getCurrentStep() {
        return currentStep;
    }

    public int getRunsCount() {
        return runsCount;
    }

    public int getWinsCount() {
        return winsCount;
    }

    public synchronized void start(final Context appContext) {
        if (running && isWorkerAlive()) {
            if (!paused) return;
            resume();
            return;
        }
        // running=true sem worker viva e o estado zumbi que fazia o Play nao fazer nada.
        // Qualquer clique em Play reconstri a thread, independente de paused.
        if (running) {
            running = false;
            paused = false;
        }
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null) {
            svc.setGesturesBlocked(false);
        }
        running = true;
        paused = false;
        attentionPaused = false;
        lastSignature = 0L;
        stallSinceMs = 0L;
        transitionUntilMs = System.currentTimeMillis() + 2500L;
        nextOcrAllowedMs = 0L;
        nextMenuScanMs = 0L;
        lastMenuText = null;
        lastMenuTextMs = 0L;
        resetCaptchaState();
        updateStep("Macro iniciado • Preparando tela...");

        workerThread = new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    runLoop(appContext.getApplicationContext());
                } catch (Throwable t) {
                    Log.e("DragonMacro", "Falha fatal na worker", t);
                }
            }
        }, "DragonMacroMobileWorker");
        workerThread.setDaemon(true);
        workerThread.start();
    }

    /**
     * Pausa imediatamente o macro e libera qualquer toque/joystick para o jogador jogar normalmente.
     */
    public synchronized void pause() {
        if (!running) {
            paused = false;
            updateStep("Macro parado • Controle livre");
            return;
        }
        paused = true;
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null) {
            svc.setGesturesBlocked(true);
        }
        updateStep("Pausado • Jogador livre para jogar");
    }

    public synchronized void resume() {
        if (!running) {
            return;
        }
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null) {
            svc.setGesturesBlocked(false);
        }
        attentionPaused = false;
        lastSignature = 0L;
        stallSinceMs = 0L;
        transitionUntilMs = System.currentTimeMillis() + TRANSITION_GRACE_MS;
        nextOcrAllowedMs = 0L;
        nextMenuScanMs = 0L;
        lastMenuText = null;
        lastMenuTextMs = 0L;
        resetCaptchaState();
        paused = false;
        updateStep("Retomando automação no jogo...");
    }

    public synchronized void stop() {
        running = false;
        paused = false;
        attentionPaused = false;
        lastSignature = 0L;
        stallSinceMs = 0L;
        transitionUntilMs = 0L;
        nextOcrAllowedMs = 0L;
        nextMenuScanMs = 0L;
        lastMenuText = null;
        lastMenuTextMs = 0L;
        resetCaptchaState();
        CaptchaOcr.close();
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null) {
            svc.setGesturesBlocked(true);
        }
        if (workerThread != null) {
            workerThread.interrupt();
            workerThread = null;
        }
        updateStep("Macro parado");
    }

    private void updateStep(final String step) {
        this.currentStep = step;
        notifyListener();
    }

    private void notifyListener() {
        final StatusListener l = this.listener;
        if (l == null) {
            return;
        }
        final boolean r = this.running;
        final boolean p = this.paused;
        final String s = this.currentStep;
        final int rc = this.runsCount;
        final int wc = this.winsCount;
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                l.onStatusChanged(r, p, s, rc, wc);
            }
        });
    }

    private boolean sleepOrWaitPause(long ms) {
        long elapsed = 0L;
        final long slice = 100L;
        while (running && elapsed < ms) {
            while (running && paused) {
                try {
                    Thread.sleep(150L);
                } catch (InterruptedException e) {
                    return false;
                }
            }
            if (!running) {
                return false;
            }
            long wait = Math.min(slice, ms - elapsed);
            try {
                Thread.sleep(wait);
            } catch (InterruptedException e) {
                return false;
            }
            elapsed += wait;
        }
        return running;
    }

    /** Janela em que o watchdog e o OCR ficam suspensos enquanto a tela troca de estado. */
    private void markTransition(long ms) {
        long now = System.currentTimeMillis();
        long until = now + ms;
        if (until > transitionUntilMs) transitionUntilMs = until;
        stallSinceMs = now;
        lastSignature = 0L;
    }

    private boolean tap(int[] coord, long holdMs, long afterWaitMs) {
        if (!running) return false;
        while (running && paused) {
            if (!sleepOrWaitPause(150L)) return false;
        }
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null && !svc.isGesturesBlocked()) {
            svc.tapBase800x600(coord[0], coord[1], holdMs);
        }
        markTransition(900L);
        return sleepOrWaitPause(afterWaitMs);
    }

    /**
     * Toca no card do menu usando o ponto REAL lido pelo OCR; se o OCR nao achou
     * a palavra, cai na coordenada base calibrada do emulador.
     */
    private boolean tapMenuWord(CaptchaOcr.ScreenText text, int[] fallback,
                                long holdMs, long afterWaitMs, String... words) {
        int[] pt = fallback;
        if (text != null) {
            int[] found = text.pointOfFirst(words);
            if (found != null) {
                pt = found;
                Log.i("DragonMacro", "Menu OCR: tocando em " + pt[0] + "," + pt[1]);
            }
        }
        return tap(pt, holdMs, afterWaitMs);
    }

    private boolean moveJoystick(int dx, int dy, long durationMs, long afterWaitMs) {
        if (!running) return false;
        while (running && paused) {
            if (!sleepOrWaitPause(150L)) return false;
        }
        DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
        if (svc != null && !svc.isGesturesBlocked()) {
            svc.joystickMoveBase800x600(dx, dy, durationMs);
        }
        return sleepOrWaitPause(afterWaitMs);
    }

    // =========================================================================
    // Detectores Exatos de Pixels (800x600) calibrados nas 8 telas do Emulador
    // =========================================================================
    private static boolean isBrightWhite(int c) {
        return Color.red(c) > 225 && Color.green(c) > 225 && Color.blue(c) > 225;
    }

    private static boolean isDarkPixel(int c, int maxChannel) {
        return Color.red(c) <= maxChannel && Color.green(c) <= maxChannel && Color.blue(c) <= maxChannel;
    }

    private static boolean isDarkGrayModal(int c) {
        int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
        return r >= 40 && r <= 80 && g >= 42 && g <= 82 && b >= 45 && b <= 86 && Math.abs(r - g) < 10;
    }

    private static boolean isBrightGreenBtn(int c) {
        int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
        return g > 165 && g > r + 40 && b < 125;
    }

    private static boolean isCyanIcon(int c) {
        int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
        return g > 170 && b > 180 && r < 95;
    }

    private static boolean isRedCloseBtn(int c) {
        int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
        return r > 185 && g < 65 && b < 65 && (r - g) > 120;
    }

    /**
     * Detecta se o jogador esta no Lobby: exige que AMBOS os lados (icone ciano Jogar na esquerda em 87,290
     * E icone ciano Areas na direita em 765,470) estejam presentes simultaneamente!
     * Isso impede falsos positivos na tela inicial do Android ou na home do Roblox.
     */
    private boolean isLobbyVisible(Bitmap bmp) {
        if (bmp == null) return false;
        boolean leftJogarCyan = isCyanIcon(bmp.getPixel(87, 290)) || isCyanIcon(bmp.getPixel(87, 296));
        boolean rightAreasCyan = isCyanIcon(bmp.getPixel(765, 470)) || isCyanIcon(bmp.getPixel(760, 466));
        return leftJogarCyan && rightAreasCyan;
    }

    /**
     * Detecta popup "Where do you want to Play?" (emu_jogar_tap.png):
     * Borda verde de Evento de Verao em (216,330) + topo escuro do modal em (400,200).
     */
    private boolean isWhereToPlayPopupOpen(Bitmap bmp) {
        if (bmp == null) return false;
        return isBrightGreenBtn(bmp.getPixel(216, 330)) && isDarkPixel(bmp.getPixel(400, 200), 32);
    }

    /**
     * Detecta popup "Corrida de Masmorra" (emu_masmorra_tap.png):
     * Botao verde "Entrar na Masmorra" em (400,368) + topo escuro do modal em (400,200).
     */
    private boolean isMasmorraPopupOpen(Bitmap bmp) {
        if (bmp == null) return false;
        return isBrightGreenBtn(bmp.getPixel(400, 368)) && isDarkPixel(bmp.getPixel(400, 200), 45);
    }

    /**
     * Detecta popup "Areas (Clique para Teletransportar)" (emu_areas_popup.png):
     * 'X' branco em (605,134) + card verde Invocar em (305,221) + topo escuro em (400,200).
     */
    private boolean isAreasPopupOpen(Bitmap bmp) {
        if (bmp == null) return false;
        int inv = bmp.getPixel(305, 221);
        boolean invGreenCyan = Color.green(inv) > 180 && Color.red(inv) < 80;
        return isBrightWhite(bmp.getPixel(605, 134)) && invGreenCyan && isDarkPixel(bmp.getPixel(400, 200), 35);
    }

    /**
     * Detecta popup do Pod "Entrar no sistema de busca de partidas?" (emu_summer_popup_opened.png):
     * Icone verde "Jogue Aqui" em (336,315) + borda verde em (282,315) + fundo escuro em (400,200).
     */
    private boolean isPodChoicePopupOpen(Bitmap bmp) {
        if (bmp == null) return false;
        return isBrightGreenBtn(bmp.getPixel(336, 315))
            && isBrightGreenBtn(bmp.getPixel(282, 315))
            && isDarkPixel(bmp.getPixel(400, 200), 32);
    }

    /**
     * Detecta popup "Abrir Portal? (Summer Hunt)" (emu_after_jogue_aqui.png):
     * Botao verde "Abrir" em (210,353) e (300,353) + fundo escuro em (400,200).
     */
    private boolean isPortalConfirmPopupOpen(Bitmap bmp) {
        if (bmp == null) return false;
        return isBrightGreenBtn(bmp.getPixel(210, 353))
            && isBrightGreenBtn(bmp.getPixel(300, 353))
            && isDarkPixel(bmp.getPixel(400, 200), 32);
    }

    /**
     * Detecta botao verde "Comecar" dentro do Pod aguardando jogadores (emu_after_abrir.png):
     * Verde brilhante em (330,455) ou (450,466) + botao vermelho "Cancelar" em (365,525).
     */
    private boolean isPodComecarVisible(Bitmap bmp) {
        if (bmp == null) return false;
        boolean greenComecar = isBrightGreenBtn(bmp.getPixel(330, 455))
            || isBrightGreenBtn(bmp.getPixel(450, 466))
            || isBrightGreenBtn(bmp.getPixel(470, 455));
        boolean redCancelar = isRedCloseBtn(bmp.getPixel(365, 525));
        return greenComecar && redCancelar;
    }

    /**
     * Detecta se a caixa "Desconectado (Reconectar)" do Roblox esta na tela.
     */
    private boolean checkAndHandleDisconnect(Bitmap bmp) {
        if (bmp == null) return false;
        int modalBg = bmp.getPixel(400, 260);
        int reconBtn = bmp.getPixel(493, 388);
        if (isDarkGrayModal(modalBg) && isBrightWhite(reconBtn)) {
            updateStep("Desconectado detectado • Clicando em Reconectar...");
            tap(BTN_RECONECTAR, 90L, 4000L);
            return true;
        }
        return false;
    }

    /**
     * Procura um botao vermelho 'X' de janelas intrusas no Lobby (ex: Perfil de outro jogador em 720,212
     * ou Passe de Batalha em 648,172) na faixa x=625..736, y=150..245 (ignorando Areas em 605,134 e aviso lateral x>=745).
     */
    private int[] findIntrudingModalCloseX(Bitmap bmp) {
        if (bmp == null) return null;
        int sumX = 0, sumY = 0, count = 0;
        for (int y = 150; y <= 245; y += 2) {
            for (int x = 625; x <= 736; x += 2) {
                if (isRedCloseBtn(bmp.getPixel(x, y))) {
                    sumX += x;
                    sumY += y;
                    count++;
                }
            }
        }
        if (count >= 10) {
            return new int[] { sumX / count, sumY / count };
        }
        return null;
    }

    /**
     * Verifica se o jogador esta realmente dentro de uma partida do Anime Adventures
     * (fora do Lobby, com o botao de engrenagem branca em 35,565 E a barra de XP preta em 400,584).
     */
    private boolean isInsideMatchStage(Bitmap bmp, boolean inLobby) {
        if (bmp == null || inLobby) return false;
        // Na home do Roblox, a barra lateral esquerda (x=38, y=88) tem o icone branco da casa "Inicio" sobre fundo #121317
        if (isBrightWhite(bmp.getPixel(38, 88)) && isDarkPixel(bmp.getPixel(15, 88), 30)) {
            return false;
        }
        boolean hasBottomXpBar = isDarkPixel(bmp.getPixel(320, 584), 25) && isDarkPixel(bmp.getPixel(480, 584), 25);
        int slot1Cost = bmp.getPixel(256, 556);
        boolean hasSlot1 = Color.red(slot1Cost) > 165 && Color.green(slot1Cost) > 120;
        return hasBottomXpBar && hasSlot1;
    }

    /**
     * Maquina de Estados Reativa (1 Acao por Captura de Tela):
     * NUNCA encadeia cliques cegos e NUNCA move o analogico sem antes confirmar visualmente o teleporte!
     */
    private void runLoop(Context ctx) {
        if (!sleepOrWaitPause(600L)) return;

        while (running) {
          try {
            DragonAccessibilityService svc = DragonAccessibilityService.getInstance();
            if (svc == null) {
                updateStep("Ative a Acessibilidade DragonMacro p/ toques");
                if (!sleepOrWaitPause(1500L)) break;
                continue;
            }

            int modeIdx = ConfigStorage.getModeIndex(ctx);
            int entryIdx = ConfigStorage.getEntryIndex(ctx);
            String modeName = ConfigStorage.MODES[modeIdx];

            Bitmap screen = svc.captureScreen800x600();
            if (screen == null) {
                updateStep("Lendo tela do jogo...");
                if (!sleepOrWaitPause(700L)) break;
                continue;
            }

            if (checkAndHandleDisconnect(screen)) {
                screen.recycle();
                continue;
            }

            boolean inLobby = isLobbyVisible(screen);
            boolean whereToPlayOpen = isWhereToPlayPopupOpen(screen);
            boolean masmorraOpen = isMasmorraPopupOpen(screen);
            boolean areasOpen = isAreasPopupOpen(screen);
            boolean podChoiceOpen = isPodChoicePopupOpen(screen);
            boolean portalOpen = isPortalConfirmPopupOpen(screen);
            boolean podComecarOpen = isPodComecarVisible(screen);
            boolean inStage = isInsideMatchStage(screen, inLobby);
            int[] intrudingCloseX = inLobby ? findIntrudingModalCloseX(screen) : null;

            boolean anyPopup = whereToPlayOpen || masmorraOpen || areasOpen
                || podChoiceOpen || portalOpen || podComecarOpen;

            // Transicao (loading, teleporte, troca de menu): nem OCR nem watchdog.
            // Foi aqui que o clique no Play parecia travar: o OCR bloqueava o worker
            // por ate 5s em cada tick de uma tela que ainda estava carregando.
            if (System.currentTimeMillis() < transitionUntilMs) {
                screen.recycle();
                if (!sleepOrWaitPause(500L)) break;
                continue;
            }

            // Rede de seguranca: se o pixel exato nao reconhecer o menu (celular com
            // aspect ratio diferente), o OCR embutido le o texto e acha o card no ponto real.
            CaptchaOcr.ScreenText menuText = null;
            long menuScanNow = System.currentTimeMillis();
            // Reaproveita a ultima leitura por ate 1.5s: um unico OCR cobre varios ticks,
            // senao o popup sumiria no tick seguinte e o loop reabriria o menu.
            if (lastMenuText != null && menuScanNow - lastMenuTextMs <= 1500L) {
                menuText = lastMenuText;
            }
            if (!inStage && !anyPopup && menuScanNow >= nextMenuScanMs) {
                nextMenuScanMs = menuScanNow + 1200L;
                menuText = CaptchaOcr.readScreen(screen);
                lastMenuText = menuText;
                lastMenuTextMs = menuScanNow;
            }
            if (menuText != null) {
                if (menuText.has("where do you want to play", "misty village", "regular stages")) {
                    whereToPlayOpen = true;
                } else if (menuText.has("clique para teletransportar")) {
                    areasOpen = true;
                } else if (menuText.has("entrar no sistema de busca", "encontrar partida")) {
                    podChoiceOpen = true;
                } else if (menuText.has("corrida de masmorra", "entrar na masmorra")) {
                    masmorraOpen = true;
                }
                anyPopup = whereToPlayOpen || masmorraOpen || areasOpen
                    || podChoiceOpen || portalOpen || podComecarOpen;
                if (anyPopup) {
                    Log.i("DragonMacro", "Menu reconhecido por OCR: " + menuText.text);
                }
            }

            // Captcha so com overlay claro. Tela neutra de loading NAO e captcha.
            boolean attentionLikely = isAttentionOverlay(screen);
            if (attentionLikely && tryAutoSolveCaptcha(ctx, screen)) {
                screen.recycle();
                continue;
            }

            if (checkStallOrCaptcha(ctx, screen, inLobby, inStage, anyPopup)) {
                screen.recycle();
                if (!sleepOrWaitPause(700L)) break;
                continue;
            }
            screen.recycle();

            Log.i("DragonMacro", "State: inLobby=" + inLobby
                + " whereToPlay=" + whereToPlayOpen
                + " masmorra=" + masmorraOpen
                + " areas=" + areasOpen
                + " podChoice=" + podChoiceOpen
                + " portal=" + portalOpen
                + " comecar=" + podComecarOpen
                + " inStage=" + inStage);

            // 1. PRIORIDADE MAXIMA: Botao verde "Comecar" (401, 466) visivel no Pod!
            if (podComecarOpen) {
                updateStep("Pod pronto • Clicando em Começar (401, 466)!");
                markTransition(TRANSITION_GRACE_MS);
                if (!tap(BTN_POD_COMECAR, 95L, 3500L)) break;
                continue;
            }

            // 2. Popup "Abrir Portal? (Summer Hunt)" visivel -> Clicar em "Abrir" (254, 353)!
            if (portalOpen) {
                updateStep("Confirmando Abrir Portal (254, 353)...");
                markTransition(TRANSITION_GRACE_MS);
                if (!tap(BTN_PORTAL_ABRIR, 90L, 1400L)) break;
                continue;
            }

            // 3. Popup "Entrar no sistema de busca de partidas?" (Jogue Aqui / Encontrar Partida) visivel!
            if (podChoiceOpen) {
                markTransition(TRANSITION_GRACE_MS);
                if (entryIdx == 0) {
                    updateStep("Pod: clicando em Encontrar Partida (465, 330)");
                    if (!tap(BTN_POD_ENCONTRAR_PARTIDA, 90L, 1400L)) break;
                } else {
                    updateStep("Pod: clicando em Jogue Aqui (336, 330)");
                    if (!tap(BTN_POD_JOGUE_AQUI, 90L, 1400L)) break;
                }
                continue;
            }

            // 4. Popup "Corrida de Masmorra" aberto -> Clicar no botao verde "Entrar na Masmorra" (400, 389)!
            if (masmorraOpen) {
                updateStep("Masmorra aberta • Clicando em Entrar na Masmorra (400, 389)");
                markTransition(TRANSITION_GRACE_MS);
                if (!tap(BTN_ENTRAR_MASMORRA, 95L, 3500L)) break;
                continue;
            }

            // 5. Popup "Where do you want to Play?" aberto -> Clicar no card do modo e caminhar ate o circulo!
            if (whereToPlayOpen) {
                markTransition(10000L);
                if (modeIdx == 0) {
                    updateStep("Teleportando para Evento de Verão...");
                    if (!tapMenuWord(menuText, BTN_JOGAR_EVENTO_VERAO, 90L, 2300L,
                            "evento de verao", "evento de verão")) break;
                    // Apos o teleporte confirmado para o conves do navio, usa Visao Computacional (Visual Homing)
                    // para mirar diretamente no brilho laranja/neon do portal de Evento sem depender do angulo da camera!
                    walkVisualHomingIntoSummerPod(svc);
                } else {
                    updateStep("Teleportando para Regular Stages...");
                    if (!tapMenuWord(menuText, BTN_JOGAR_REGULAR_STAGES, 90L, 2300L,
                            "regular stages")) break;
                    walkIntoPodUntilPopupOpens(svc, new int[][] {
                        { -48, -120, 1300 },
                        { -35, -120, 1150 }
                    });
                }
                continue;
            }

            // 6. Popup "Areas (Clique para Teletransportar)" aberto -> Clicar no destino do modo e caminhar ate o pod!
            if (areasOpen) {
                markTransition(10000L);
                if (modeIdx == 3) {
                    updateStep("Áreas: teleportando para Incursões / Raid...");
                    if (!tapMenuWord(menuText, BTN_AREAS_INCURSOES_RAID, 90L, 2300L,
                            "incursões", "incursoes", "raid")) break;
                    walkIntoPodUntilPopupOpens(svc, new int[][] {
                        { -72, -35, 1400 },
                        { -72, -35, 1250 }
                    });
                } else if (modeIdx == 5) {
                    updateStep("Áreas: teleportando para Castelo Infinito...");
                    if (!tapMenuWord(menuText, BTN_AREAS_CASTELO_INFINITO, 90L, 2500L,
                            "castelo infinito", "mansão do infinito", "mansao do infinito")) break;
                } else {
                    updateStep("Áreas: teleportando para Desafios...");
                    if (!tapMenuWord(menuText, BTN_AREAS_DESAFIOS, 90L, 2300L,
                            "desafios", "desafio", "challenge")) break;
                    walkIntoPodUntilPopupOpens(svc, new int[][] {
                        { 0, -125, 1300 },
                        { 0, -125, 1100 }
                    });
                }
                continue;
            }

            // 7. Se estiver no Lobby com uma janela intrusa (ex: Perfil de outro jogador ou Passe de Batalha), fecha no X vermelho!
            if (inLobby && intrudingCloseX != null) {
                updateStep("Fechando janela intrusa (" + intrudingCloseX[0] + ", " + intrudingCloseX[1] + ")...");
                if (!tap(intrudingCloseX, 80L, 900L)) break;
                continue;
            }

            // 8. Jogador esta no Lobby limpo (nenhum popup aberto):
            if (inLobby) {
                if (modeIdx == 0) {
                    // Se o circulo laranja do Evento de Verao ja estiver visivel na frente do personagem no conves,
                    // caminha direto para dentro dele sem precisar reabrir o menu Jogar!
                    Bitmap deckBmp = svc.captureScreen800x600();
                    boolean alreadyNearSummerPod = isOrangePodRingNearFeet(deckBmp);
                    if (deckBmp != null) deckBmp.recycle();
                    if (alreadyNearSummerPod) {
                        updateStep("Portal de Evento visível • Entrando no círculo...");
                        walkVisualHomingIntoSummerPod(svc);
                        continue;
                    }
                    markTransition(TRANSITION_GRACE_MS);
                    updateStep("Lobby: abrindo menu Jogar (87, 305)...");
                    if (!tap(BTN_LEFT_JOGAR, 85L, 1200L)) break;
                } else if (modeIdx == 2 || modeIdx == 4) {
                    markTransition(TRANSITION_GRACE_MS);
                    updateStep("Lobby: abrindo menu Jogar (87, 305)...");
                    if (!tap(BTN_LEFT_JOGAR, 85L, 1200L)) break;
                } else if (modeIdx == 1) {
                    markTransition(TRANSITION_GRACE_MS);
                    updateStep("Lobby: abrindo menu Masmorra (41, 415)...");
                    if (!tap(BTN_LEFT_MASMORRA, 85L, 1200L)) break;
                } else {
                    markTransition(TRANSITION_GRACE_MS);
                    updateStep("Lobby: abrindo menu Áreas (765, 474)...");
                    if (!tap(BTN_RIGHT_AREAS, 85L, 1200L)) break;
                }
                continue;
            }

            // 9. Jogador esta DENTRO DA PARTIDA (Stage confirmado!)
            if (inStage) {
                updateStep("Partida: Vote Start / Wave (408, 134)");
                if (!tap(BTN_VOTE_YES, 80L, 700L)) break;

                if (modeIdx == 0) {
                    updateStep("Partida: verificando carta de Evento (245, 315)");
                    if (!tap(BTN_CARD_LEFT, 85L, 600L)) break;
                }

                for (int slot = 1; slot <= 6 && running; slot++) {
                    if (!ConfigStorage.isSlotEnabled(ctx, slot)) {
                        continue;
                    }
                    Bitmap checkBmp = svc.captureScreen800x600();
                    if (checkBmp != null) {
                        boolean stillInStage = isInsideMatchStage(checkBmp, isLobbyVisible(checkBmp));
                        checkBmp.recycle();
                        if (!stillInStage) {
                            break;
                        }
                    }
                    updateStep("Partida: posicionando/upando Slot " + slot);
                    int[] slotCoord = UNIT_SLOTS[slot - 1];
                    int[] placeCoord = PLACE_GRID[slot - 1];
                    if (!tap(slotCoord, 75L, 420L)) break;
                    if (!tap(placeCoord, 85L, 520L)) break;
                }

                if (!running) break;

                if (ConfigStorage.isAutoNextEnabled(ctx)) {
                    if (!tap(BTN_NEXT_STAGE, 85L, 1000L)) break;
                }

                runsCount++;
                winsCount++;
                sendOptionalWebhook(ctx, modeName, runsCount, winsCount);
                if (!sleepOrWaitPause(1200L)) break;
                continue;
            }

            // 10. Caso contrario (tela de carregamento ou fora da partida): aguarda sem clicar em nada!
            updateStep("Aguardando Lobby ou Partida do Anime Adventures...");
            if (!sleepOrWaitPause(1000L)) break;
          } catch (Throwable t) {
            // Sem este catch uma excecao qualquer matava a worker e o botao Play
            // apenas chamava resume() — o macro ficava "rodando" sem nenhum tick.
            Log.e("DragonMacro", "Erro no loop — recuperando", t);
            transitionUntilMs = System.currentTimeMillis() + 2000L;
            updateStep("Erro no loop • recuperando...");
            if (!sleepOrWaitPause(1500L)) break;
          }
        }
        // Nao redefine running/paused aqui: start(), pause() e stop() sao os donos do estado.
        // Se a worker cair, isWorkerAlive() falha e o proximo Play reconstri a thread.
        Log.i("DragonMacro", "Worker encerrada");
    }

    /**
     * Localiza a posicao horizontal (X em 800x600) do circulo laranja brilhante e do letreiro neon
     * do Evento de Verao no conves do navio para guiar o analogico diretamente ate o portal,
     * independentemente de onde a camera estiver virada!
     */
    private int findSummerPodTargetX(Bitmap bmp) {
        if (bmp == null) return -1;
        long sumX = 0;
        int count = 0;
        for (int y = 55; y < 430; y += 3) {
            for (int x = 125; x < 580; x += 3) {
                int c = bmp.getPixel(x, y);
                int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
                boolean orangeRing = (r > 190) && (g >= 100 && g <= 215) && (b < 95) && ((r - b) > 110);
                boolean neonBorder = (r > 210) && (g > 210) && (b >= 135 && b <= 205)
                    && (Math.abs(r - g) < 25) && ((r - b) > 25);
                if (orangeRing || neonBorder) {
                    sumX += x;
                    count++;
                }
            }
        }
        if (count >= 45) {
            return (int) (sumX / count);
        }
        return -1;
    }

    /**
     * Verifica se o anel laranja brilhante do portal de Evento ja esta visivel no chao do conves (y=260..445).
     */
    private boolean isOrangePodRingNearFeet(Bitmap bmp) {
        if (bmp == null) return false;
        int orangeCount = 0;
        for (int y = 260; y < 445; y += 3) {
            for (int x = 140; x < 580; x += 3) {
                int c = bmp.getPixel(x, y);
                int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
                if (r > 195 && g >= 100 && g <= 215 && b < 90 && (r - b) > 115) {
                    orangeCount++;
                }
            }
        }
        return orangeCount >= 40;
    }

    /**
     * Caminha guiado por visao (Visual Homing) ate o circulo do Evento de Verao,
     * parando no exato instante em que o popup do Pod abrir na tela!
     */
    private void walkVisualHomingIntoSummerPod(DragonAccessibilityService svc) {
        int[][] fallbackSteps = new int[][] {
            { -65, -195, 1350 },
            {  24, -195, 1350 },
            {  15, -195, 1250 },
            {   0, -195, 1200 }
        };
        for (int i = 0; i < 4 && running && !paused; i++) {
            Bitmap check = svc.captureScreen800x600();
            int targetX = -1;
            if (check != null) {
                boolean opened = isPodChoicePopupOpen(check)
                    || isPortalConfirmPopupOpen(check)
                    || isPodComecarVisible(check);
                if (!opened) {
                    targetX = findSummerPodTargetX(check);
                }
                check.recycle();
                if (opened) {
                    Log.i("DragonMacro", "Visual Homing: popup do Pod abriu no passo " + i + "!");
                    return;
                }
            }
            int dx = fallbackSteps[i][0];
            int dy = fallbackSteps[i][1];
            long dur = fallbackSteps[i][2];
            if (targetX > 0) {
                dx = Math.max(-75, Math.min(75, Math.round((targetX - 400) * 0.45f)));
                dy = -195;
            }
            Log.i("DragonMacro", "Visual Homing step " + (i + 1) + ": targetX=" + targetX + " -> dx=" + dx + " dy=" + dy);
            updateStep("Guiando até o portal de Evento (" + (i + 1) + "/4)...");
            if (!moveJoystick(dx, dy, dur, 450L)) {
                return;
            }
        }
    }

    /**
     * Caminha passo a passo apos um teleporte confirmado, parando no exato instante em que
     * o popup do Pod ("Jogue Aqui / Encontrar Partida", "Abrir Portal" ou "Comecar") abrir na tela!
     */
    private void walkIntoPodUntilPopupOpens(DragonAccessibilityService svc, int[][] steps) {
        for (int i = 0; i < steps.length && running && !paused; i++) {
            Bitmap check = svc.captureScreen800x600();
            if (check != null) {
                boolean opened = isPodChoicePopupOpen(check)
                    || isPortalConfirmPopupOpen(check)
                    || isPodComecarVisible(check);
                check.recycle();
                if (opened) {
                    return;
                }
            }
            updateStep("Caminhando até o portal (" + (i + 1) + "/" + steps.length + ")...");
            if (!moveJoystick(steps[i][0], steps[i][1], steps[i][2], 500L)) {
                return;
            }
        }
    }

    // =========================================================================
    // Watchdog de travamento / Captcha de verificacao humana
    // =========================================================================

    /**
     * Assinatura barata da tela para detectar "nada mudou": amostra uma grade 20x15
     * em ARGB e faz um hash FNV-1a. Duas captures identicas produzem o mesmo long.
     */
    private long computeScreenSignature(Bitmap bmp) {
        if (bmp == null) return 0L;
        long hash = 1469598103934665603L; // FNV offset basis
        int w = bmp.getWidth(), h = bmp.getHeight();
        for (int gy = 0; gy < 15; gy++) {
            int y = (int) (((gy + 0.5f) / 15f) * h);
            if (y >= h) y = h - 1;
            for (int gx = 0; gx < 20; gx++) {
                int x = (int) (((gx + 0.5f) / 20f) * w);
                if (x >= w) x = w - 1;
                hash ^= (bmp.getPixel(x, y) & 0xFFFFFFFFL);
                hash *= 1099511628211L; // FNV prime
            }
        }
        return hash;
    }

    /**
     * Heuristica de "overlay de atencao" (captcha / verificacao humana do Roblox):
     * painel claro e grande no centro, cercado por area escura, sem nenhum marcador
     * conhecido de Lobby ou de Partida. Retorna true quando a tela parece pedir
     * interacao humana.
     */
    private boolean isAttentionOverlay(Bitmap bmp) {
        if (bmp == null) return false;
        if (isLobbyVisible(bmp)) return false;
        if (isInsideMatchStage(bmp, false)) return false;

        int light = 0, total = 0;
        // Janela central onde captchas/verificacoes costumam ficar
        for (int y = 120; y <= 480; y += 6) {
            for (int x = 160; x <= 640; x += 6) {
                int c = bmp.getPixel(x, y);
                int r = Color.red(c), g = Color.green(c), b = Color.blue(c);
                total++;
                if (r > 200 && g > 200 && b > 200) {
                    light++;
                }
            }
        }
        if (total == 0) return false;
        float lightRatio = (float) light / (float) total;

        // Bordas (moldura do overlay) devem estar escuras
        int edge = 0, edgeTotal = 0;
        for (int x = 20; x <= 780; x += 12) {
            int c = bmp.getPixel(x, 40);
            edgeTotal++;
            if (isDarkPixel(c, 60)) edge++;
        }
        float darkEdgeRatio = edgeTotal == 0 ? 0f : (float) edge / (float) edgeTotal;

        // Painel claro dominante no centro + moldura escura => overlay de atencao
        return lightRatio >= 0.42f && darkEdgeRatio >= 0.55f;
    }

    private void resetCaptchaState() {
        captchaAttempts = 0;
        captchaFailedRounds = 0;
        captchaLastCode = "";
        captchaCooldownUntilMs = 0L;
        DragonKeyboardService.clearPending();
    }

    /**
     * Tenta resolver o captcha 100% no aparelho: OCR (ML Kit) le o codigo visivel,
     * o macro toca no campo, o DragonKeyboardService digita e confirma no Verify.
     * Retorna true se consumiu o tick (chamador deve dar continue no loop).
     */
    private boolean tryAutoSolveCaptcha(Context ctx, Bitmap bmp) {
        if (!ConfigStorage.isCaptchaAutoSolveEnabled(ctx)) return false;
        long now = System.currentTimeMillis();
        if (now < captchaCooldownUntilMs || now < nextOcrAllowedMs) return false;
        nextOcrAllowedMs = now + OCR_RATE_LIMIT_MS;

        CaptchaOcr.Result result = CaptchaOcr.recognize(bmp);
        if (!result.detected) return false;

        String code = result.code.replaceAll("[^A-Za-z0-9]", "");
        if (code.length() < 3) {
            // Prompt sem codigo legivel NAO pode consumir o tick: isso prendia o loop
            // para sempre e o Play parecia nao fazer nada.
            updateStep("Captcha: codigo ainda ilegivel • seguindo...");
            return false;
        }

        captchaAttempts++;
        int[] fieldPt = CaptchaOcr.pointOf(result.codeBox,
            CAPTCHA_FIELD_FALLBACK[0], CAPTCHA_FIELD_FALLBACK[1]);
        int[] verifyPt = CaptchaOcr.pointOf(result.verifyBox,
            CAPTCHA_VERIFY_FALLBACK[0], CAPTCHA_VERIFY_FALLBACK[1]);

        updateStep("Resolvendo captcha (" + code + ") • tentativa " + captchaAttempts);
        Log.i("DragonMacro", "Captcha OCR: '" + code + "' debug='" + result.debugText + "'");

        // 1) Foca o campo do captcha.
        if (!tap(fieldPt, 90L, 300L)) return true;

        // 2) Fila o codigo no IME e toca novamente para abrir o teclado/foco.
        DragonKeyboardService.queueText(code);
        if (!tap(fieldPt, 90L, 350L)) return true;

        // 3) Confirma no botao Verify/Submit.
        if (!tap(verifyPt, 90L, 1600L)) return true;

        DragonKeyboardService.clearPending();
        captchaLastCode = code;

        if (captchaAttempts >= 6) {
            captchaFailedRounds++;
            Log.w("DragonMacro", "Captcha: 6 tentativas sem sucesso — rodada "
                + captchaFailedRounds + ", cooldown de 8s");
            captchaCooldownUntilMs = System.currentTimeMillis() + 8000L;
            captchaAttempts = 0;
        }
        return true;
    }

    /**
     * Se a tela nao evolui (assinatura igual) por mais de getStallSeconds(), ou se um
     * overlay de atencao aparecer, pausa o macro e dispara um alerta unico com screenshot.
     * O jogador resolve o captcha manualmente e retoma com o botao Play.
     */
    private boolean checkStallOrCaptcha(Context ctx, Bitmap bmp, boolean inLobby, boolean inStage,
                                        boolean anyPopup) {
        long now = System.currentTimeMillis();
        long sig = computeScreenSignature(bmp);
        boolean neutralScreen = !inLobby && !inStage && !anyPopup;

        if (sig != lastSignature) {
            lastSignature = sig;
            stallSinceMs = now;
        }

        boolean captchaOverlay = isAttentionOverlay(bmp);
        long stallMs = stallSinceMs == 0L ? 0L : (now - stallSinceMs);
        long thresholdMs = ConfigStorage.getStallSeconds(ctx) * 1000L;

        // Enquanto o auto-solve esta ligado, o watchdog nao pode pausar em cima do
        // OCR: ele deixa o ciclo continuar e tenta de novo no proximo tick permitido.
        if (captchaOverlay && ConfigStorage.isCaptchaAutoSolveEnabled(ctx)
                && captchaFailedRounds < 2) {
            updateStep("Captcha visível • lendo código no aparelho...");
            return false;
        }

        boolean stuck = neutralScreen && stallSinceMs != 0L && stallMs >= thresholdMs;

        if (!captchaOverlay && !stuck) {
            return false;
        }
        if (!ConfigStorage.isCaptchaAutoPauseEnabled(ctx)) {
            // Apenas avisa no texto, sem pausar
            updateStep("⚠ Possível captcha/bloqueio na tela • verifique o jogo");
            return false;
        }
        if (attentionPaused) {
            return true;
        }

        attentionPaused = true;
        String reason = captchaOverlay
            ? "Captcha / verificação humana detectada"
            : "Tela travada por " + (stallMs / 1000L) + "s sem progresso";
        pause();
        updateStep("⛔ " + reason + " • macro pausado, resolva e retome");

        // Alerta unico a cada 60s para nao floodar o webhook
        if (now - lastCaptchaAlertMs > 60000L) {
            lastCaptchaAlertMs = now;
            sendAttentionAlert(ctx, reason, bmp);
        }
        return true;
    }

    /** Envia alerta de captcha/bloqueio com screenshot (multipart) para o webhook. */
    private void sendAttentionAlert(final Context ctx, final String reason, final Bitmap screenshot) {
        final String urlStr = ConfigStorage.getWebhookUrl(ctx);
        if (urlStr == null || urlStr.isEmpty()) {
            return;
        }
        final byte[] png;
        try {
            java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
            if (screenshot != null) {
                screenshot.compress(Bitmap.CompressFormat.PNG, 90, bos);
            }
            png = bos.toByteArray();
        } catch (Throwable t) {
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection conn = null;
                try {
                    String boundary = "----DragonMacro" + System.currentTimeMillis();
                    URL url = new URL(urlStr);
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setConnectTimeout(6000);
                    conn.setReadTimeout(8000);
                    conn.setRequestMethod("POST");
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);

                    String payloadJson = "{\"content\":\"🐉 **DragonMacro Mobile APK** • ⛔ " + reason
                        + " • macro pausado. Resolva no jogo e toque em Play para retomar.\"}";

                    OutputStream os = conn.getOutputStream();
                    java.io.DataOutputStream dos = new java.io.DataOutputStream(os);

                    dos.writeBytes("--" + boundary + "\r\n");
                    dos.writeBytes("Content-Disposition: form-data; name=\"payload_json\"\r\n\r\n");
                    dos.write(payloadJson.getBytes(StandardCharsets.UTF_8));
                    dos.writeBytes("\r\n");

                    if (png.length > 0) {
                        dos.writeBytes("--" + boundary + "\r\n");
                        dos.writeBytes("Content-Disposition: form-data; name=\"file\"; filename=\"captcha.png\"\r\n");
                        dos.writeBytes("Content-Type: image/png\r\n\r\n");
                        dos.write(png);
                        dos.writeBytes("\r\n");
                    }

                    dos.writeBytes("--" + boundary + "--\r\n");
                    dos.flush();
                    dos.close();
                    conn.getResponseCode();
                } catch (Throwable ignored) {
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }
        }).start();
    }

    private void sendOptionalWebhook(final Context ctx, final String modeName, final int runs, final int wins) {
        final String urlStr = ConfigStorage.getWebhookUrl(ctx);
        if (urlStr == null || urlStr.isEmpty()) {
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection conn = null;
                try {
                    URL url = new URL(urlStr);
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setConnectTimeout(4000);
                    conn.setReadTimeout(4000);
                    conn.setRequestMethod("POST");
                    conn.setRequestProperty("Content-Type", "application/json; charset=UTF-8");
                    conn.setDoOutput(true);
                    String payload = "{\"content\":\"🐉 **DragonMacro Mobile APK** • Ciclo #"
                        + runs + " concluído no modo **" + modeName
                        + "** (Vitórias: " + wins + ")\"}";
                    byte[] bytes = payload.getBytes(StandardCharsets.UTF_8);
                    OutputStream os = conn.getOutputStream();
                    os.write(bytes);
                    os.flush();
                    os.close();
                    conn.getResponseCode();
                } catch (Throwable ignored) {
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }
        }).start();
    }
}
