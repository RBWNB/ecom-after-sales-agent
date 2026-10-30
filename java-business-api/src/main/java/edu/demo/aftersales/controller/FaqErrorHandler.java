package edu.demo.aftersales.controller;

import java.util.Map;
import java.util.NoSuchElementException;

import org.springframework.dao.DataAccessException;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice(assignableTypes = {FaqController.class, InternalFaqController.class})
public class FaqErrorHandler {
    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, Object>> invalid(IllegalArgumentException failure) {
        return response(400, "FAQ_VALIDATION_REJECTED", failure.getMessage());
    }

    @ExceptionHandler(NoSuchElementException.class)
    public ResponseEntity<Map<String, Object>> missing(NoSuchElementException failure) {
        return response(404, "FAQ_NOT_FOUND", "FAQ不存在");
    }

    @ExceptionHandler(IllegalStateException.class)
    public ResponseEntity<Map<String, Object>> conflict(IllegalStateException failure) {
        return response(409, "FAQ_CONFLICT", "FAQ请求内容或状态冲突，请读取现状并重试原请求");
    }

    @ExceptionHandler(DataAccessException.class)
    public ResponseEntity<Map<String, Object>> storage(DataAccessException failure) {
        return response(503, "FAQ_STORAGE_UNAVAILABLE", "FAQ权威存储暂不可用");
    }

    private static ResponseEntity<Map<String, Object>> response(int status, String code, String message) {
        return ResponseEntity.status(status).body(Map.of("ok", false, "code", code, "message", message));
    }
}
