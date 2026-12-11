package edu.demo.aftersales.service.storage;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.Locale;
import java.util.Set;
import javax.imageio.ImageIO;
import javax.imageio.stream.MemoryCacheImageInputStream;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 按实际格式解码静态图片，限制解码像素并重编码为不含原始元数据的静态图片。
 */
public final class StaticImage {
    public static final int MAX_BYTES = 5 * 1024 * 1024;
    private static final int MAX_PIXELS = 24_000_000;
    public static final int PHOTO_EDGE = 1800;
    public static final int AVATAR_EDGE = 512;
    private static final Set<String> FORMATS = Set.of("jpg", "jpeg", "png", "webp");

    private StaticImage() {}

    /** 校验后供存储使用的安全内容。 */
    public record Photo(byte[] bytes, String mediaType) {}

    public static Photo read(byte[] original, int maxEdge) {
        if (original.length > MAX_BYTES) throw tooLarge();
        try (var input = new MemoryCacheImageInputStream(new ByteArrayInputStream(original))) {
            var readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) throw invalid();
            var reader = readers.next();
            try {
                if (!FORMATS.contains(reader.getFormatName().toLowerCase(Locale.ROOT))) throw invalid();
                reader.setInput(input, true, true);
                int width = reader.getWidth(0);
                int height = reader.getHeight(0);
                if (width <= 0 || height <= 0 || (long) width * height > MAX_PIXELS) throw tooLarge();
                int stride = Math.ceilDiv(Math.max(width, height), maxEdge);
                var parameters = reader.getDefaultReadParam();
                parameters.setSourceSubsampling(stride, stride, 0, 0);
                BufferedImage image = reader.read(0, parameters);
                boolean alpha = image.getColorModel().hasAlpha();
                BufferedImage clean = new BufferedImage(image.getWidth(), image.getHeight(),
                        alpha ? BufferedImage.TYPE_INT_ARGB : BufferedImage.TYPE_INT_RGB);
                var graphics = clean.createGraphics();
                try {
                    graphics.drawImage(image, 0, 0, null);
                } finally {
                    graphics.dispose();
                }
                var buffer = new ByteArrayOutputStream();
                if (!ImageIO.write(clean, alpha ? "png" : "jpeg", buffer)) throw invalid();
                if (buffer.size() > MAX_BYTES) throw tooLarge();
                return new Photo(buffer.toByteArray(), alpha ? "image/png" : "image/jpeg");
            } finally {
                reader.dispose();
            }
        } catch (IOException | IllegalArgumentException failure) {
            throw invalid();
        }
    }

    private static ResponseStatusException invalid() {
        return new ResponseStatusException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "请选择可读取的 JPEG、PNG 或 WebP 图片");
    }

    private static ResponseStatusException tooLarge() {
        return new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "图片体积或分辨率超出限制");
    }
}
