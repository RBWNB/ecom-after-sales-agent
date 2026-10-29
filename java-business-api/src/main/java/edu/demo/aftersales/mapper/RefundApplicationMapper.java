package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.RefundApplicationEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface RefundApplicationMapper extends BaseMapper<RefundApplicationEntity> {
    @Select("SELECT * FROM refund_application WHERE idempotency_key = #{key} FOR UPDATE")
    RefundApplicationEntity selectByIdempotencyKeyForUpdate(@Param("key") String key);

    @Select("SELECT * FROM refund_application WHERE idempotency_key = #{key}")
    RefundApplicationEntity selectByIdempotencyKey(@Param("key") String key);

    @Select("SELECT COUNT(*) FROM refund_application WHERE idempotency_key = #{key}")
    long countByIdempotencyKey(@Param("key") String key);
}
