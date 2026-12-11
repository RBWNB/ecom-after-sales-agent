package edu.demo.aftersales.service.storage;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/11
 * @Description 验证共用图片解码能够拒绝非图片，且头像和商品图应用各自尺寸限制。
 */
class StaticImageTest {
    @Test
    void resizesAvatarsWithoutChangingProductImagePolicy() throws Exception {
        var bytes = new ByteArrayOutputStream();
        ImageIO.write(new BufferedImage(850, 640, BufferedImage.TYPE_INT_ARGB), "png", bytes);
        var picture = StaticImage.read(bytes.toByteArray(), StaticImage.PHOTO_EDGE);
        var avatar = StaticImage.read(bytes.toByteArray(), StaticImage.AVATAR_EDGE);
        assertThat(avatar.mediaType()).isEqualTo("image/png");
        assertThat(ImageIO.read(new ByteArrayInputStream(avatar.bytes())).getWidth()).isEqualTo(425);
        assertThat(ImageIO.read(new ByteArrayInputStream(picture.bytes())).getWidth()).isEqualTo(850);
    }

    @Test
    void rejectsNonImagesAndOversizedPayloads() {
        var invalid = assertThrows(ResponseStatusException.class,
                () -> StaticImage.read(new byte[]{1, 2, 3}, StaticImage.PHOTO_EDGE));
        var oversized = assertThrows(ResponseStatusException.class,
                () -> StaticImage.read(new byte[StaticImage.MAX_BYTES + 1], StaticImage.AVATAR_EDGE));
        assertThat(invalid.getStatusCode()).isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
        assertThat(oversized.getStatusCode()).isEqualTo(HttpStatus.PAYLOAD_TOO_LARGE);
    }
}
