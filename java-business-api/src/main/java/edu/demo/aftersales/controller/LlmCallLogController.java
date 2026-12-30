package edu.demo.aftersales.controller;

import edu.demo.aftersales.dto.LlmCallLogModels.BatchRequest;
import edu.demo.aftersales.dto.LlmCallLogModels.BatchResult;
import edu.demo.aftersales.dto.LlmCallLogModels.CountResult;
import edu.demo.aftersales.dto.LlmCallLogModels.Receipt;
import edu.demo.aftersales.service.telemetry.LlmCallLogService;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 提供 AI 调用元数据的批量接收与轮次对账接口，仅在 MySQL 业务模式启用。
 */
@RestController
@RequestMapping("/internal/telemetry/llm-calls")
@Profile("business-mysql")
public class LlmCallLogController {
    private final LlmCallLogService service;
    private final Scheduler jdbcBlockingScheduler;

    public LlmCallLogController(LlmCallLogService service, Scheduler jdbcBlockingScheduler) {
        this.service = service;
        this.jdbcBlockingScheduler = jdbcBlockingScheduler;
    }

    @PostMapping("/batch")
    public Mono<BatchResult> insertBatch(@RequestBody BatchRequest request) {
        if (request == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体不能为空");
        }
        return Mono.fromCallable(() -> service.insertBatch(request.calls()))
                .subscribeOn(jdbcBlockingScheduler);
    }

    @GetMapping("/count")
    public Mono<CountResult> countByTurn(@RequestParam("turn_id") String turnId) {
        return Mono.fromCallable(() -> service.countByTurn(turnId))
                .subscribeOn(jdbcBlockingScheduler);
    }

    @GetMapping("/receipts")
    public Mono<java.util.List<Receipt>> receipts(@RequestParam("turn_id") String turnId) {
        return Mono.fromCallable(() -> service.receipts(turnId))
                .subscribeOn(jdbcBlockingScheduler);
    }
}
