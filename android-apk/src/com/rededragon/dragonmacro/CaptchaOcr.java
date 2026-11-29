package com.rededragon.dragonmacro;

import android.graphics.Bitmap;
import android.graphics.Rect;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * OCR on-device (ML Kit) para o captcha de verificacao humana do Roblox.
 * Nao depende de PC, nem de servico externo: o codigo e lido da propria
 * screenshot 800x600 e devolvido junto com os pontos de clique.
 */
public final class CaptchaOcr {

    public static final class Result {
        public final boolean detected;
        public final String code;
        public final Rect codeBox;
        public final Rect verifyBox;
        public final String debugText;

        private Result(boolean detected, String code, Rect codeBox, Rect verifyBox, String debugText) {
            this.detected = detected;
            this.code = code;
            this.codeBox = codeBox;
            this.verifyBox = verifyBox;
            this.debugText = debugText;
        }

        static Result none(String debug) {
            return new Result(false, "", null, null, debug);
        }
    }

    private static final List<String> PROMPT_WORDS = Arrays.asList(
        "enter the code", "type the numbers", "enter code", "type the code",
        "captcha", "verification", "human verification",
        "digite o codigo", "digite os numeros", "verificacao"
    );
    private static final List<String> VERIFY_WORDS = Arrays.asList(
        "verify", "submit", "confirm", "enviar", "verificar", "continuar", "continue"
    );
    private static final Pattern CODE_RE = Pattern.compile("^[A-Za-z0-9]{3,8}$");

    private static volatile TextRecognizer recognizer = null;

    private static TextRecognizer recognizer() {
        if (recognizer == null) {
            synchronized (CaptchaOcr.class) {
                if (recognizer == null) {
                    recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
                }
            }
        }
        return recognizer;
    }

    /** Libera o recognizer (chamado quando o macro para, para nao segurar memoria). */
    public static void close() {
        TextRecognizer r = recognizer;
        if (r != null) {
            try { r.close(); } catch (Throwable ignored) {}
            recognizer = null;
        }
    }

    private static final class Token {
        final String text;
        final String compact;
        final Rect box;
        Token(String text, Rect box) {
            this.text = text;
            this.compact = compact(text);
            this.box = box;
        }
        int cx() { return box.left + box.width() / 2; }
        int cy() { return box.top + box.height() / 2; }
    }

    private static String compact(String s) {
        if (s == null) return "";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            char c = Character.toLowerCase(s.charAt(i));
            if (c >= 'a' && c <= 'z' || c >= '0' && c <= '9') sb.append(c);
        }
        return sb.toString();
    }

    private static boolean containsWord(String haystack, String needle) {
        return haystack.contains(needle);
    }

    /** Texto da tela inteira, usado para reconhecer menus do jogo independente do layout. */
    public static final class ScreenText {
        private final List<Token> tokens;
        public final String text;
        public final String compactText;

        private ScreenText(List<Token> tokens, String text) {
            this.tokens = tokens;
            this.text = text;
            this.compactText = compact(text);
        }

        public boolean has(String... needles) {
            if (needles == null) return false;
            for (String n : needles) {
                if (n == null || n.isEmpty()) continue;
                if (compactText.contains(compact(n))) return true;
            }
            return false;
        }

        /** Ponto central do primeiro token que casa com qualquer palavra, ou null. */
        public int[] pointOfFirst(String... needles) {
            if (needles == null) return null;
            for (String n : needles) {
                String want = compact(n);
                if (want.isEmpty()) continue;
                for (Token t : tokens) {
                    if (t.box == null) continue;
                    if (t.compact.contains(want)) {
                        return new int[] { t.cx(), t.cy() };
                    }
                }
            }
            return null;
        }
    }

    private static List<Token> collectTokens(Text text) {
        List<Token> tokens = new ArrayList<>();
        if (text == null) return tokens;
        List<Text.TextBlock> blocks = text.getTextBlocks();
        if (blocks == null) return tokens;
        for (Text.TextBlock block : blocks) {
            for (Text.Line line : block.getLines()) {
                for (Text.Element el : line.getElements()) {
                    String t = el.getText();
                    if (t == null || t.trim().isEmpty()) continue;
                    t = t.trim();
                    Rect box = el.getBoundingBox();
                    if (box == null) continue;
                    tokens.add(new Token(t, box));
                }
            }
        }
        return tokens;
    }

    private static String debugOf(List<Token> tokens) {
        StringBuilder debug = new StringBuilder();
        for (Token t : tokens) {
            if (debug.length() >= 320) break;
            debug.append(t.text).append(' ');
        }
        return debug.toString().trim();
    }

    /**
     * Le a tela inteira e devolve o texto com os pontos de cada palavra.
     * Usado para achar os menus do Anime Adventures (selecao de modos, Areas, Pod)
     * em qualquer resolucao/aspect ratio, sem depender de pixel exato.
     */
    public static ScreenText readScreen(Bitmap bmp) {
        if (bmp == null || bmp.isRecycled()) return new ScreenText(new ArrayList<Token>(), "");
        try {
            InputImage image = InputImage.fromBitmap(bmp, 0);
            Text text = Tasks.await(recognizer().process(image), 5, TimeUnit.SECONDS);
            List<Token> tokens = collectTokens(text);
            String all = text == null ? "" : text.getText();
            return new ScreenText(tokens, all == null ? "" : all);
        } catch (Throwable t) {
            return new ScreenText(new ArrayList<Token>(), "");
        }
    }

    /** Le a tela e devolve o resultado do captcha (detectado + codigo + pontos). */
    public static Result recognize(Bitmap bmp) {
        if (bmp == null || bmp.isRecycled()) return Result.none("");
        try {
            InputImage image = InputImage.fromBitmap(bmp, 0);
            Text text = Tasks.await(recognizer().process(image), 5, TimeUnit.SECONDS);
            List<Token> tokens = collectTokens(text);
            String debugText = debugOf(tokens);

            Token prompt = null;
            for (Token t : tokens) {
                for (String w : PROMPT_WORDS) {
                    if (containsWord(t.compact, w)) {
                        prompt = t;
                        break;
                    }
                }
                if (prompt != null) break;
            }
            if (prompt == null) return Result.none(debugText);

            Token best = null;
            double bestDist = Double.MAX_VALUE;
            for (Token t : tokens) {
                String token = t.text;
                if (!CODE_RE.matcher(token).matches()) continue;
                if (isBanned(token)) continue;
                if (t == prompt) continue;
                double dist = Math.abs(t.cy() - prompt.cy()) + 0.35 * Math.abs(t.cx() - prompt.cx());
                if (t.cy() < prompt.cy() - prompt.box.height()) dist += 400.0;
                if (dist < bestDist) {
                    bestDist = dist;
                    best = t;
                }
            }

            Token verify = null;
            for (Token t : tokens) {
                for (String w : VERIFY_WORDS) {
                    if (containsWord(t.compact, w)) {
                        verify = t;
                        break;
                    }
                }
                if (verify != null) break;
            }

            String code = best == null ? "" : best.text;
            return new Result(true, code,
                best == null ? null : best.box,
                verify == null ? null : verify.box,
                debugText);
        } catch (Throwable t) {
            return Result.none("ocr erro: " + t.getMessage());
        }
    }

    private static boolean isBanned(String token) {
        String c = compact(token);
        for (String w : PROMPT_WORDS) if (c.equals(w)) return true;
        for (String w : VERIFY_WORDS) if (c.equals(w)) return true;
        return false;
    }

    /** Converte caixa OCR em ponto base 800x600 com fallback para o centro da tela. */
    public static int[] pointOf(Rect box, int fallbackX, int fallbackY) {
        if (box == null) return new int[] { fallbackX, fallbackY };
        int x = box.left + box.width() / 2;
        int y = box.top + box.height() / 2;
        if (x < 5 || y < 5) return new int[] { fallbackX, fallbackY };
        return new int[] { x, y };
    }
}
