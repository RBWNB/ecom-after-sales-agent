package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.RefundPreview;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 退款预检数据访问接口，区分只读查询与事务锁行，并受条件约束消费预检。
 */
@Mapper
public interface RefundPreviewMapper extends BaseMapper<RefundPreview> {
    @Select("SELECT * FROM refund_preview WHERE token_hash = #{tokenHash}")
    RefundPreview selectByTokenHash(@Param("tokenHash") String tokenHash);

    // 提交事务使用锁行读取，避免并发消费同一预检；状态展示使用上方的普通查询。
    @Select("SELECT * FROM refund_preview WHERE token_hash = #{tokenHash} FOR UPDATE")
    RefundPreview selectByTokenHashForUpdate(@Param("tokenHash") String tokenHash);

    @Update("UPDATE refund_preview SET preview_status = 'CONSUMED', consumed_at = #{consumedAt}, reason = #{reason}, notes = #{notes} WHERE preview_id = #{previewId} AND preview_status = 'ELIGIBLE'")
    int consumeEligiblePreview(@Param("previewId") String previewId, @Param("consumedAt") java.time.LocalDateTime consumedAt,
                               @Param("reason") String reason, @Param("notes") String notes);
}
