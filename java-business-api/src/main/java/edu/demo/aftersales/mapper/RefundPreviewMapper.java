package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.RefundPreviewEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

@Mapper
public interface RefundPreviewMapper extends BaseMapper<RefundPreviewEntity> {
    @Select("SELECT * FROM refund_preview WHERE token_hash = #{tokenHash}")
    RefundPreviewEntity selectByTokenHash(@Param("tokenHash") String tokenHash);

    @Select("SELECT * FROM refund_preview WHERE token_hash = #{tokenHash} FOR UPDATE")
    RefundPreviewEntity selectByTokenHashForUpdate(@Param("tokenHash") String tokenHash);

    @Update("UPDATE refund_preview SET preview_status = 'CONSUMED', consumed_at = #{consumedAt}, reason = #{reason}, notes = #{notes} WHERE preview_id = #{previewId} AND preview_status = 'ELIGIBLE'")
    int consumeEligiblePreview(@Param("previewId") String previewId, @Param("consumedAt") java.time.LocalDateTime consumedAt,
                               @Param("reason") String reason, @Param("notes") String notes);
}
