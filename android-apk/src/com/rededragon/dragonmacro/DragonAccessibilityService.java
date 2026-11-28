package com.rededragon.dragonmacro;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.os.Build;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Display;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executor;
import java.util.concurrent.TimeUnit;

public class DragonAccessibilityService extends AccessibilityService {

    private static volatile DragonAccessibilityService instance;
    private volatile boolean gesturesBlocked = false;

    public static DragonAccessibilityService getInstance() {
        return instance;
    }

    public static boolean isServiceConnected() {
        return instance != null;
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
        gesturesBlocked = false;
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // Nao intercepta eventos de texto ou dados privados do jogador
    }

    @Override
    public void onInterrupt() {
        gesturesBlocked = true;
    }

    @Override
    public void onDestroy() {
        if (instance == this) {
            instance = null;
        }
        super.onDestroy();
    }

    /**
     * Bloqueia ou libera novos gestos imediatamente (usado quando o jogador clica em Minimizar/Pausar).
     */
    public void setGesturesBlocked(boolean blocked) {
        this.gesturesBlocked = blocked;
    }

    public boolean isGesturesBlocked() {
        return gesturesBlocked;
    }

    /**
     * Garante sempre dimensoes em modo Paisagem (Landscape: largura > altura), pois o Roblox roda em Paisagem.
     */
    public int[] getLandscapeScreenSize() {
        DisplayMetrics dm = new DisplayMetrics();
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm != null && wm.getDefaultDisplay() != null) {
            wm.getDefaultDisplay().getRealMetrics(dm);
        } else {
            dm = getResources().getDisplayMetrics();
        }
        int rawW = dm.widthPixels > 0 ? dm.widthPixels : 800;
        int rawH = dm.heightPixels > 0 ? dm.heightPixels : 600;
        int w = Math.max(rawW, rawH);
        int h = Math.min(rawW, rawH);
        return new int[] { w, h };
    }

    /**
     * Converte coordenadas base 800x600 (paisagem do DragonMacro) para a resolucao real da tela.
     */
    public int[] scaleFrom800x600(int baseX, int baseY) {
        int[] sz = getLandscapeScreenSize();
        int screenW = sz[0];
        int screenH = sz[1];
        int x = Math.max(4, Math.min(screenW - 4, Math.round((baseX / 800.0f) * screenW)));
        int y = Math.max(4, Math.min(screenH - 4, Math.round((baseY / 600.0f) * screenH)));
        return new int[] { x, y };
    }

    /**
     * Executa um toque sincrono (aguarda o término real do gesto) na coordenada base 800x600.
     */
    public boolean tapBase800x600(int baseX, int baseY, long holdMs) {
        if (gesturesBlocked) {
            return false;
        }
        int[] pt = scaleFrom800x600(baseX, baseY);
        return dispatchTapRaw(pt[0], pt[1], holdMs);
    }

    public boolean dispatchTapRaw(int rawX, int rawY, long holdMs) {
        if (gesturesBlocked) {
            return false;
        }
        try {
            Path path = new Path();
            path.moveTo(rawX, rawY);
            long duration = Math.max(55L, Math.min(600L, holdMs));
            GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(path, 0L, duration);
            GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(stroke)
                .build();
            final CountDownLatch latch = new CountDownLatch(1);
            boolean ok = dispatchGesture(gesture, new GestureResultCallback() {
                @Override
                public void onCompleted(GestureDescription gestureDescription) {
                    latch.countDown();
                }

                @Override
                public void onCancelled(GestureDescription gestureDescription) {
                    latch.countDown();
                }
            }, null);
            if (ok) {
                latch.await(duration + 350L, TimeUnit.MILLISECONDS);
            }
            return ok;
        } catch (Throwable t) {
            return false;
        }
    }

    /**
     * Executa um swipe sincrono em coordenadas base 800x600.
     */
    public boolean swipeBase800x600(int x1, int y1, int x2, int y2, long durationMs) {
        if (gesturesBlocked) {
            return false;
        }
        int[] p1 = scaleFrom800x600(x1, y1);
        int[] p2 = scaleFrom800x600(x2, y2);
        return dispatchSwipeRaw(p1[0], p1[1], p2[0], p2[1], durationMs);
    }

    /**
     * Move o analogico virtual do Roblox Mobile com um UNICO stroke continuo e sincrono
     * estritamente dentro da zona segura do analogico inferior esquerdo (x=85..245, y=340..540),
     * aguardando o gesto terminar 100% antes de liberar o proximo comando para NUNCA girar a camera!
     */
    public boolean joystickMoveBase800x600(int deltaBaseX, int deltaBaseY, long durationMs) {
        if (gesturesBlocked) {
            return false;
        }
        int centerBaseX = 158;
        int centerBaseY = 468;
        // Permite puxar o analogico ate y=250 (218px de curso) para cruzar rapido a zona morta e caminhar na velocidade maxima!
        int targetBaseX = Math.max(75, Math.min(255, centerBaseX + deltaBaseX));
        int targetBaseY = Math.max(250, Math.min(550, centerBaseY + deltaBaseY));

        int[] start = scaleFrom800x600(centerBaseX, centerBaseY);
        int[] end = scaleFrom800x600(targetBaseX, targetBaseY);
        return dispatchSwipeRaw(start[0], start[1], end[0], end[1], durationMs);
    }

    public boolean dispatchSwipeRaw(int startX, int startY, int endX, int endY, long durationMs) {
        if (gesturesBlocked) {
            return false;
        }
        try {
            Path path = new Path();
            path.moveTo(startX, startY);
            path.lineTo(endX, endY);
            long duration = Math.max(120L, Math.min(3500L, durationMs));
            GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(path, 0L, duration);
            GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(stroke)
                .build();
            final CountDownLatch latch = new CountDownLatch(1);
            boolean ok = dispatchGesture(gesture, new GestureResultCallback() {
                @Override
                public void onCompleted(GestureDescription gestureDescription) {
                    latch.countDown();
                }

                @Override
                public void onCancelled(GestureDescription gestureDescription) {
                    latch.countDown();
                }
            }, null);
            if (ok) {
                // Aguarda o dedo virtual soltar completamente a tela antes de permitir qualquer outro toque!
                latch.await(duration + 450L, TimeUnit.MILLISECONDS);
            }
            return ok;
        } catch (Throwable t) {
            return false;
        }
    }

    private volatile Bitmap lastCapturedBitmap = null;
    private volatile long lastCaptureTimeMs = 0L;

    /**
     * Captura a tela atual usando a API nativa do AccessibilityService (Android 11+ / API 30+)
     * com android:canTakeScreenshot="true", respeitando o intervalo minimo do Android (~350ms).
     */
    public synchronized Bitmap captureScreen800x600() {
        if (Build.VERSION.SDK_INT < 30) {
            return null;
        }
        long now = System.currentTimeMillis();
        long sinceLast = now - lastCaptureTimeMs;
        if (sinceLast < 380L && sinceLast >= 0L) {
            try {
                Thread.sleep(380L - sinceLast);
            } catch (InterruptedException ignored) {}
        }

        final Bitmap[] holder = new Bitmap[1];
        final CountDownLatch latch = new CountDownLatch(1);
        try {
            Executor directExec = new Executor() {
                @Override
                public void execute(Runnable command) {
                    command.run();
                }
            };
            takeScreenshot(Display.DEFAULT_DISPLAY, directExec, new TakeScreenshotCallback() {
                @Override
                public void onSuccess(ScreenshotResult screenshot) {
                    try {
                        Bitmap hw = Bitmap.wrapHardwareBuffer(
                            screenshot.getHardwareBuffer(),
                            screenshot.getColorSpace()
                        );
                        if (hw != null) {
                            Bitmap sw = hw.copy(Bitmap.Config.ARGB_8888, false);
                            hw.recycle();
                            if (sw != null) {
                                if (sw.getWidth() != 800 || sw.getHeight() != 600) {
                                    holder[0] = Bitmap.createScaledBitmap(sw, 800, 600, true);
                                    sw.recycle();
                                } else {
                                    holder[0] = sw;
                                }
                            }
                        }
                        screenshot.getHardwareBuffer().close();
                    } catch (Throwable t) {
                        Log.w("DragonMacro", "Erro ao converter screenshot: " + t);
                    } finally {
                        latch.countDown();
                    }
                }

                @Override
                public void onFailure(int errorCode) {
                    Log.w("DragonMacro", "takeScreenshot falhou com codigo: " + errorCode);
                    latch.countDown();
                }
            });
            latch.await(1500L, TimeUnit.MILLISECONDS);
        } catch (Throwable t) {
            Log.w("DragonMacro", "Excecao em captureScreen800x600: " + t);
        }

        if (holder[0] != null) {
            lastCaptureTimeMs = System.currentTimeMillis();
            if (lastCapturedBitmap != null && !lastCapturedBitmap.isRecycled()) {
                lastCapturedBitmap.recycle();
            }
            lastCapturedBitmap = holder[0].copy(Bitmap.Config.ARGB_8888, false);
            return holder[0];
        }
        if (lastCapturedBitmap != null && !lastCapturedBitmap.isRecycled()) {
            return lastCapturedBitmap.copy(Bitmap.Config.ARGB_8888, false);
        }
        return null;
    }
}
