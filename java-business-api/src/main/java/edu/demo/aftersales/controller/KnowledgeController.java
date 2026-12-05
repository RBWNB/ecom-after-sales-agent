package edu.demo.aftersales.controller;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.Map;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.knowledge.KnowledgeService;
import edu.demo.aftersales.service.knowledge.KnowledgeSettings;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.MediaType;
import org.springframework.http.codec.multipart.FilePart;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 提供管理员文档上传和解析确认入口，文件有界接收且同步存储调度到JDBC阻塞池。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
@RequestMapping("/api/admin/knowledge")
public class KnowledgeController {
    private final KnowledgeService service;
    private final KnowledgeSettings settings;
    private final Scheduler scheduler;
    public KnowledgeController(KnowledgeService service,KnowledgeSettings settings,Scheduler jdbcBlockingScheduler) {
        this.service=service;this.settings=settings;this.scheduler=jdbcBlockingScheduler;
    }
    @GetMapping("/documents")
    public Mono<Map<String,Object>> list(@RequestParam(defaultValue="0") int offset,@RequestParam(defaultValue="20") int limit) {
        return Mono.fromCallable(()->service.list(offset,limit)).subscribeOn(scheduler);
    }
    @GetMapping("/versions/{id}")
    public Mono<Map<String,Object>> detail(@PathVariable String id) { return Mono.fromCallable(()->service.detail(id)).subscribeOn(scheduler); }
    @PostMapping(value="/documents",consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(org.springframework.http.HttpStatus.ACCEPTED)
    public Mono<Map<String,Object>> upload(@RequestPart("metadata") JsonNode metadata,@RequestPart("file") FilePart file,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) { return uploadFile(null,metadata,file,actor); }
    @PostMapping(value="/documents/{id}/versions",consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(org.springframework.http.HttpStatus.ACCEPTED)
    public Mono<Map<String,Object>> version(@PathVariable String id,@RequestPart("metadata") JsonNode metadata,@RequestPart("file") FilePart file,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) { return uploadFile(id,metadata,file,actor); }
    private Mono<Map<String,Object>> uploadFile(String id,JsonNode metadata,FilePart file,PortalAccount actor) {
        return DataBufferUtils.join(file.content(),settings.maxBytes)
            .switchIfEmpty(Mono.error(new IllegalArgumentException("原件不能为空"))).map(buffer->{
            try { byte[] bytes=new byte[buffer.readableByteCount()];buffer.read(bytes);return bytes; }
            finally { DataBufferUtils.release(buffer); }
        }).flatMap(bytes->Mono.fromCallable(()->service.upload(id,actor.id(),metadata,file.filename(),bytes)).subscribeOn(scheduler));
    }
    @PostMapping("/versions/{id}/confirm")
    public Mono<Map<String,Object>> confirm(@PathVariable String id,@RequestBody JsonNode input,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(()->service.confirm(id,input,actor.id())).subscribeOn(scheduler);
    }
    @PostMapping("/versions/{id}/retry")
    public Mono<Map<String,Object>> retry(@PathVariable String id,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(()->service.retry(id,actor.id())).subscribeOn(scheduler);
    }
    @DeleteMapping("/documents/{id}")
    @ResponseStatus(org.springframework.http.HttpStatus.NO_CONTENT)
    public Mono<Void> delete(@PathVariable String id,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromRunnable(()->service.delete(id,actor.id())).subscribeOn(scheduler).then();
    }
}
