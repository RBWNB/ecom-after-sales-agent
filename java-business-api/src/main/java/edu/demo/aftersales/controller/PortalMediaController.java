package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.PortalMediaService;
import edu.demo.aftersales.service.business.PortalMediaService.Image;
import edu.demo.aftersales.service.storage.StaticImage;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.core.io.buffer.DataBufferLimitException;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/11
 * @Description 接收有界图片上传，并通过当前会话授权的业务路径读取图片。
 */
@RestController
@ConditionalOnProperty(name = {"after-sales.portal-media.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class PortalMediaController {
    private static final String PRODUCT = "/api/staff/products/{product}/image";
    private static final String ORDER = "/api/customer/orders/{order}/image";
    private static final String AVATAR = "/api/auth/me/avatar";
    private final PortalMediaService media;
    private final Scheduler io;

    public PortalMediaController(PortalMediaService media, @Qualifier("portalMediaScheduler") Scheduler io) {
        this.media = media;
        this.io = io;
    }

    @PutMapping(value = PRODUCT, consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> uploadProduct(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String product, @RequestParam int version, @RequestBody Flux<DataBuffer> body) {
        return upload(body).flatMap(bytes -> write(() -> media.setProduct(actor, product, version, bytes)));
    }

    @DeleteMapping(PRODUCT)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> removeProduct(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String product, @RequestParam int version) {
        return write(() -> media.setProduct(actor, product, version, null));
    }

    @PutMapping(value = AVATAR, consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> uploadAvatar(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @RequestParam(required = false) UUID current, @RequestBody Flux<DataBuffer> body) {
        return upload(body).flatMap(bytes -> write(() -> media.setAvatar(actor, current, bytes)));
    }

    @DeleteMapping(AVATAR)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> removeAvatar(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @RequestParam UUID current) {
        return write(() -> media.setAvatar(actor, current, null));
    }

    @GetMapping(PRODUCT)
    public Mono<ResponseEntity<byte[]>> product(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String product, @RequestParam UUID v) {
        return Mono.fromCallable(() -> send(media.productImage(actor, product, v))).subscribeOn(io);
    }

    @GetMapping("/api/customer/products/{product}/image")
    public Mono<ResponseEntity<byte[]>> catalog(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String product, @RequestParam UUID v) {
        return Mono.fromCallable(() -> send(media.catalogImage(actor, product, v))).subscribeOn(io);
    }

    @GetMapping(ORDER)
    public Mono<ResponseEntity<byte[]>> order(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String order, @RequestParam UUID v) {
        return Mono.fromCallable(() -> send(media.orderImage(actor, order, v))).subscribeOn(io);
    }

    @GetMapping(AVATAR)
    public Mono<ResponseEntity<byte[]>> avatar(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @RequestParam UUID v) {
        return Mono.fromCallable(() -> send(media.avatarImage(actor, v))).subscribeOn(io);
    }

    private Mono<Void> write(Runnable action) {
        return Mono.<Void>fromRunnable(action).subscribeOn(io);
    }

    private static Mono<byte[]> upload(Flux<DataBuffer> body) {
        return DataBufferUtils.join(body, StaticImage.MAX_BYTES)
                .switchIfEmpty(Mono.error(new ResponseStatusException(HttpStatus.BAD_REQUEST, "请先选择图片")))
                .onErrorMap(DataBufferLimitException.class, failure ->
                        new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "图片超过 5 MB"))
                .map(buffer -> {
                    try {
                        byte[] bytes = new byte[buffer.readableByteCount()];
                        buffer.read(bytes);
                        return bytes;
                    } finally {
                        DataBufferUtils.release(buffer);
                    }
                });
    }

    private static ResponseEntity<byte[]> send(Image image) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .header("X-Content-Type-Options", "nosniff")
                .contentType(MediaType.parseMediaType(image.contentType())).body(image.data());
    }
}
