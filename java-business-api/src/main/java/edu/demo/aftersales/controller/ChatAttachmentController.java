package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.ChatAttachmentService;
import edu.demo.aftersales.service.business.ChatAttachmentService.Download;
import edu.demo.aftersales.service.business.ChatAttachmentService.Scope;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.core.io.buffer.DataBufferLimitException;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;
import edu.demo.aftersales.service.business.CustomerCases;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 绑定聊天会话权限与附件 API，限制请求体，并在专用线程读写私有图片。
 */
@RestController
@ConditionalOnProperty(name = {"after-sales.chat-attachments.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class ChatAttachmentController {
    private static final String CUSTOMER = "/api/customer/orders/{order}/chat/{thread}/attachments";
    private static final String STAFF = "/api/handoffs/{room}/attachments";
    private final ChatAttachmentService attachments;
    private final WebClient agent;
    private final Scheduler io;
    private final CustomerCases cases;

    public ChatAttachmentController(ChatAttachmentService attachments, WebClient agentWebClient,
                                    Scheduler attachmentIoScheduler, CustomerCases cases) {
        this.cases=cases;
        this.attachments = attachments;
        this.agent = agentWebClient;
        this.io = attachmentIoScheduler;
    }

    @PostMapping(value = CUSTOMER, consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public Mono<Map<String, Object>> upload(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String order, @PathVariable String thread, @RequestParam UUID request_id,
            @RequestBody Flux<DataBuffer> body) {
        var scope = new Scope(actor.customerId(), order, thread);
        return verify(scope, true).then(bytes(body))
                .flatMap(data -> work(() -> attachments.upload(scope, request_id, data)));
    }

    private static final String PROOF="/api/customer/assets/evidence/{kind:ticket|refund}/{id}";
    private static final String STAFF_PROOF="/api/tickets/evidence/{kind:ticket|refund}/{id}";

    @PostMapping(value=PROOF,consumes=MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public Mono<Map<String,Object>> uploadProof(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String kind,@PathVariable String id,@RequestParam UUID request_id,@RequestBody Flux<DataBuffer> body) {
        return work(() -> cases.uploadScope(actor,kind,id)).flatMap(scope -> bytes(body)
                .flatMap(data -> work(() -> attachments.upload(scope,request_id,data))));
    }

    @GetMapping({PROOF+"/{photo}",STAFF_PROOF+"/{photo}"})
    public Mono<ResponseEntity<byte[]>> photo(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String kind,@PathVariable String id,@PathVariable String photo) {
        return work(() -> send(attachments.download(cases.photoScope(actor,kind,id,photo),photo)));
    }

    private Mono<byte[]> bytes(Flux<DataBuffer> body) {
        return DataBufferUtils.join(body, ChatAttachmentService.MAX_BYTES)
                .switchIfEmpty(Mono.error(new ResponseStatusException(HttpStatus.BAD_REQUEST, "请先选择图片")))
                .onErrorMap(DataBufferLimitException.class, error ->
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

    @GetMapping(CUSTOMER)
    public Mono<List<Map<String, Object>>> customerList(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String order, @PathVariable String thread) {
        var scope = new Scope(actor.customerId(), order, thread);
        return verify(scope, false).then(work(() -> attachments.list(scope)));
    }

    @GetMapping(CUSTOMER + "/{id}")
    public Mono<ResponseEntity<byte[]>> customerImage(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String order, @PathVariable String thread, @PathVariable String id) {
        var scope = new Scope(actor.customerId(), order, thread);
        return verify(scope, false).then(work(() -> send(attachments.download(scope, id))));
    }

    @GetMapping(STAFF)
    public Mono<List<Map<String, Object>>> staffList(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String room) {
        return work(() -> attachments.list(attachments.staffScope(actor, room)));
    }

    @GetMapping(STAFF + "/{id}")
    public Mono<ResponseEntity<byte[]>> staffImage(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String room, @PathVariable String id) {
        return work(() -> send(attachments.download(attachments.staffScope(actor, room), id)));
    }

    private Mono<Void> verify(Scope scope, boolean touch) {
        if (!scope.thread().matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}") || scope.order().length() > 40)
            return Mono.error(new ResponseStatusException(HttpStatus.BAD_REQUEST));
        WebClient.RequestHeadersSpec<?> request;
        if (touch) {
            request = agent.post().uri("/internal/storefront/sessions/{thread}/attachment-activity", scope.thread())
                    .bodyValue(Map.of("user_id", scope.customer(), "order_id", scope.order()));
        } else {
            request = agent.get().uri(uri -> uri.path("/internal/storefront/sessions/{thread}/scope")
                    .queryParam("user_id", scope.customer()).queryParam("order_id", scope.order()).build(scope.thread()));
        }
        return request.retrieve().onStatus(status -> status.is4xxClientError(), response ->
                Mono.just(new ResponseStatusException(response.statusCode().value() == 409
                        ? HttpStatus.CONFLICT : HttpStatus.NOT_FOUND))).toBodilessEntity().then();
    }

    private <T> Mono<T> work(Callable<T> job) {
        return Mono.fromCallable(job).subscribeOn(io);
    }

    private static ResponseEntity<byte[]> send(Download image) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .header("X-Content-Type-Options", "nosniff")
                .contentType(MediaType.parseMediaType(image.mediaType())).body(image.bytes());
    }
}
