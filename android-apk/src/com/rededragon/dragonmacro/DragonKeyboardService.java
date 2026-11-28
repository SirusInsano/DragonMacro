package com.rededragon.dragonmacro;

import android.inputmethodservice.InputMethodService;
import android.view.KeyEvent;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;

/**
 * Teclado (IME) do DragonMacro responsavel por digitar o codigo do captcha
 * diretamente no campo de texto focado do Roblox, sem depender de PC.
 *
 * O macro coloca o texto pendente aqui e, quando o Roblox foca o campo do
 * captcha e chama o teclado, este servico faz commitText no InputConnection.
 */
public class DragonKeyboardService extends InputMethodService {

    private static volatile DragonKeyboardService instance = null;
    private static volatile String pendingText = null;
    private static volatile long pendingSinceMs = 0L;

    public static boolean isInstalled() {
        return instance != null;
    }

    /** Fila um texto para ser digitado no proximo campo focado. */
    public static void queueText(String text) {
        if (text == null || text.isEmpty()) return;
        pendingText = text;
        pendingSinceMs = System.currentTimeMillis();
        DragonKeyboardService svc = instance;
        if (svc != null) {
            svc.flushPending();
        }
    }

    public static void clearPending() {
        pendingText = null;
        pendingSinceMs = 0L;
    }

    public static boolean hasPending() {
        return pendingText != null && !pendingText.isEmpty();
    }

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;
    }

    @Override
    public void onDestroy() {
        if (instance == this) instance = null;
        super.onDestroy();
    }

    @Override
    public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        flushPending();
    }

    @Override
    public void onStartInput(EditorInfo info, boolean restarting) {
        super.onStartInput(info, restarting);
        flushPending();
    }

    private void flushPending() {
        String text = pendingText;
        if (text == null || text.isEmpty()) return;
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) return;
        ic.commitText(text, 1);
        pendingText = null;
        pendingSinceMs = 0L;
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            // Nao fecha o teclado enquanto ha texto pendente do macro.
            if (hasPending()) return true;
        }
        return super.onKeyDown(keyCode, event);
    }
}
