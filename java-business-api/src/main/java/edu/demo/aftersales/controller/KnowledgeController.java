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
 * @Description 提供登录工作台文档上传和解析确认入口，文件有界接收且同步存储调度到JDBC阻塞池。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
@RequestMapping({"/api/admin/knowledge","/api/staff/knowledge/{shop}"})
public class KnowledgeController {
    private final KnowledgeService service;
    private final KnowledgeSettings settings;
    @org.springframework.beans.factory.annotation.Autowired private edu.demo.aftersales.service.knowledge.KnowledgeScopes scopes;
    private final Scheduler scheduler;
    public KnowledgeController(KnowledgeService service,KnowledgeSettings settings,Scheduler jdbcBlockingScheduler) {
        this.service=service;this.settings=settings;this.scheduler=jdbcBlockingScheduler;
    }
    @GetMapping("/documents")
    public Mono<Map<String,Object>> list(@PathVariable(required=false) String shop,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,@RequestParam(defaultValue="0") int offset,@RequestParam(defaultValue="20") int limit) {
        return Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.list(offset,limit))).subscribeOn(scheduler);
    }
    @GetMapping("/versions/{id}")
    public Mono<Map<String,Object>> detail(@PathVariable(required=false) String shop,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,@PathVariable String id) { return Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.detail(id))).subscribeOn(scheduler); }
    @PostMapping(value="/documents",consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(org.springframework.http.HttpStatus.ACCEPTED)
    public Mono<Map<String,Object>> upload(@PathVariable(required=false) String shop,@RequestPart("metadata") JsonNode metadata,@RequestPart("file") FilePart file,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) { return uploadFile(shop,null,metadata,file,actor); }
    @PostMapping(value="/documents/{id}/versions",consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(org.springframework.http.HttpStatus.ACCEPTED)
    public Mono<Map<String,Object>> version(@PathVariable(required=false) String shop,@PathVariable String id,@RequestPart("metadata") JsonNode metadata,@RequestPart("file") FilePart file,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) { return uploadFile(shop,id,metadata,file,actor); }
    private Mono<Map<String,Object>> uploadFile(String shop,String id,JsonNode metadata,FilePart file,PortalAccount actor) {
        return DataBufferUtils.join(file.content(),settings.maxBytes)
            .switchIfEmpty(Mono.error(new IllegalArgumentException("原件不能为空"))).map(buffer->{
            try { byte[] bytes=new byte[buffer.readableByteCount()];buffer.read(bytes);return bytes; }
            finally { DataBufferUtils.release(buffer); }
        }).flatMap(bytes->Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.upload(id,actor.id(),metadata,file.filename(),bytes))).subscribeOn(scheduler));
    }
    @PostMapping("/versions/{id}/confirm")
    public Mono<Map<String,Object>> confirm(@PathVariable(required=false) String shop,@PathVariable String id,@RequestBody JsonNode input,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.confirm(id,input,actor.id()))).subscribeOn(scheduler);
    }
    @PostMapping("/versions/{id}/control")
    public Mono<Map<String,Object>> control(@PathVariable(required=false) String shop,@PathVariable String id,
            @RequestBody JsonNode input,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.control(id,input,actor.id()))).subscribeOn(scheduler);
    }
    @PostMapping("/versions/{id}/retry")
    public Mono<Map<String,Object>> retry(@PathVariable(required=false) String shop,@PathVariable String id,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(()->scopes.seat(actor.id(),shop,()->service.retry(id,actor.id()))).subscribeOn(scheduler);
    }
    @DeleteMapping("/documents/{id}")
    @ResponseStatus(org.springframework.http.HttpStatus.NO_CONTENT)
    public Mono<Void> delete(@PathVariable(required=false) String shop,@PathVariable String id,@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromRunnable(()->scopes.seat(actor.id(),shop,()->{service.delete(id,actor.id());return null;})).subscribeOn(scheduler).then();
    }
}
