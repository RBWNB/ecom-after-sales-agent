package edu.demo.aftersales.mapper;

import java.time.LocalDateTime;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.FaqDocument;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description FAQ源记录数据访问接口，提供锁行查询、租约领取及带版本条件的同步状态更新。
 */
@Mapper
public interface FaqDocumentMapper extends BaseMapper<FaqDocument> {
    @Select("SELECT * FROM faq_document WHERE faq_id = #{id} FOR UPDATE")
    FaqDocument selectForUpdate(@Param("id") String id);

    @Select("SELECT * FROM faq_document WHERE maintainer_id = #{actor} AND create_request_id = #{key} FOR UPDATE")
    FaqDocument selectByRequestForUpdate(@Param("actor") String actor, @Param("key") String key);

    @Select("SELECT * FROM faq_document WHERE index_fingerprint = #{fingerprint} AND attempts < 3 AND "
            + "((sync_state IN ('PENDING','RETRY_WAIT') AND (next_retry_at IS NULL OR next_retry_at <= #{now})) "
            + "OR (sync_state = 'RUNNING' AND lease_until <= #{now})) "
            + "ORDER BY created_at, faq_id LIMIT 1 FOR UPDATE SKIP LOCKED")
    FaqDocument selectClaimable(@Param("now") LocalDateTime now, @Param("fingerprint") String fingerprint);

    @Update("UPDATE faq_document SET sync_state = 'FAILED', safe_error_code = 'SYNC_CONFIRMATION_PENDING', "
            + "lease_token = NULL, lease_until = NULL, next_retry_at = NULL, updated_at = #{now} "
            + "WHERE sync_state = 'RUNNING' AND attempts >= 3 AND lease_until <= #{now}")
    int recoverExhausted(@Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET deleted_at = #{now}, deleted_by = #{actor}, "
            + "desired_revision = desired_revision + 1, sync_state = 'PENDING', attempts = 0, "
            + "safe_error_code = NULL, next_retry_at = #{now}, lease_token = NULL, lease_until = NULL, "
            + "updated_at = #{now} WHERE faq_id = #{id} AND deleted_at IS NULL")
    int markDeleted(@Param("id") String id, @Param("actor") String actor, @Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET sync_state = 'PENDING', attempts = 0, safe_error_code = NULL, "
            + "next_retry_at = #{now}, lease_token = NULL, lease_until = NULL, updated_at = #{now} WHERE faq_id = #{id}")
    int resetRetry(@Param("id") String id, @Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET index_fingerprint = #{fingerprint}, desired_revision = desired_revision + 1, synced_revision = 0, "
            + "sync_state = 'PENDING', attempts = 0, safe_error_code = NULL, next_retry_at = #{now}, "
            + "lease_token = NULL, lease_until = NULL, updated_at = #{now} WHERE faq_id = #{id}")
    int retarget(@Param("id") String id, @Param("fingerprint") String fingerprint, @Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET sync_state = 'RUNNING', attempts = attempts + 1, lease_token = #{token}, "
            + "lease_until = #{until}, next_retry_at = NULL, updated_at = #{now} WHERE faq_id = #{id}")
    int claim(@Param("id") String id, @Param("token") String token, @Param("until") LocalDateTime until,
              @Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET synced_revision = desired_revision, sync_state = 'READY', safe_error_code = NULL, "
            + "lease_token = NULL, lease_until = NULL, next_retry_at = NULL, updated_at = #{now} "
            + "WHERE faq_id = #{id} AND desired_revision = #{revision} AND content_hash = #{hash} "
            + "AND index_fingerprint = #{fingerprint} AND lease_token = #{token} AND lease_until > #{now}")
    int acknowledge(@Param("id") String id, @Param("revision") long revision, @Param("hash") String hash,
                    @Param("fingerprint") String fingerprint, @Param("token") String token,
                    @Param("now") LocalDateTime now);

    @Update("UPDATE faq_document SET sync_state = #{state}, safe_error_code = #{code}, lease_token = NULL, "
            + "lease_until = NULL, next_retry_at = #{next}, updated_at = #{now} "
            + "WHERE faq_id = #{id} AND desired_revision = #{revision} AND index_fingerprint = #{fingerprint} "
            + "AND content_hash = #{hash} AND lease_token = #{token}")
    int fail(@Param("id") String id, @Param("revision") long revision, @Param("hash") String hash,
             @Param("fingerprint") String fingerprint, @Param("token") String token, @Param("state") String state,
             @Param("code") String code, @Param("next") LocalDateTime next, @Param("now") LocalDateTime now);
}
