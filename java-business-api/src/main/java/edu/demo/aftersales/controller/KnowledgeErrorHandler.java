package edu.demo.aftersales.controller;

import java.util.Map;
import java.util.NoSuchElementException;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.dao.DataAccessException;
import org.springframework.core.io.buffer.DataBufferLimitException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 将知识导入异常映射为固定安全错误码，不返回文件原文、路径或内部异常。
 */
@RestControllerAdvice(assignableTypes={KnowledgeController.class,InternalKnowledgeController.class,InternalKnowledgeSearchController.class})
public class KnowledgeErrorHandler {
    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String,Object>> invalid() { return response(400,"KNOWLEDGE_INVALID"); }
    @ExceptionHandler(NoSuchElementException.class)
    public ResponseEntity<Map<String,Object>> missing() { return response(404,"KNOWLEDGE_NOT_FOUND"); }
    @ExceptionHandler(IllegalStateException.class)
    public ResponseEntity<Map<String,Object>> conflict() { return response(409,"KNOWLEDGE_CONFLICT"); }
    @ExceptionHandler(DataBufferLimitException.class)
    public ResponseEntity<Map<String,Object>> size() { return response(413,"KNOWLEDGE_INVALID"); }
    @ExceptionHandler({DataAccessException.class,java.io.UncheckedIOException.class})
    public ResponseEntity<Map<String,Object>> storage() { return response(503,"KNOWLEDGE_STORAGE_UNAVAILABLE"); }
    private static ResponseEntity<Map<String,Object>> response(int status,String code) { return ResponseEntity.status(status).body(Map.of("code",code,"message","知识资料操作未完成，请核对资料或稍后重试")); }
}
