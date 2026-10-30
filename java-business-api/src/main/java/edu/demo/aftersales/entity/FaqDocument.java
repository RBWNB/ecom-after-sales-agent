package edu.demo.aftersales.entity;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description FAQ权威源记录实体，保存不可变正文、逻辑删除信息及派生索引的持久同步状态。
 */
@TableName("faq_document")
public class FaqDocument {
    @TableId(value = "faq_id", type = IdType.INPUT)
    public String faqId;
    public String maintainerId;
    public String createRequestId;
    public String requestHash;
    public String title;
    public String category;
    public String questions;
    public String answer;
    public String tags;
    public String sourceName;
    public String sourceLocation;
    public String sourceVersion;
    public Integer contentVersion;
    public String contentHash;
    public Boolean synthetic;
    public Boolean confirmed;
    public Long desiredRevision;
    public Long syncedRevision;
    public String indexFingerprint;
    public String syncState;
    public Integer attempts;
    public String safeErrorCode;
    public LocalDateTime nextRetryAt;
    public String leaseToken;
    public LocalDateTime leaseUntil;
    public LocalDateTime deletedAt;
    public String deletedBy;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
