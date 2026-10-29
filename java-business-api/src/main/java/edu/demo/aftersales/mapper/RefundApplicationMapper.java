package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.RefundApplication;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 退款申请数据访问接口，提供幂等键查询、锁行读取与数量核对。
 */
@Mapper
public interface RefundApplicationMapper extends BaseMapper<RefundApplication> {
    @Select("SELECT * FROM refund_application WHERE idempotency_key = #{key} FOR UPDATE")
    RefundApplication selectByIdempotencyKeyForUpdate(@Param("key") String key);

    @Select("SELECT * FROM refund_application WHERE idempotency_key = #{key}")
    RefundApplication selectByIdempotencyKey(@Param("key") String key);

    @Select("SELECT COUNT(*) FROM refund_application WHERE idempotency_key = #{key}")
    long countByIdempotencyKey(@Param("key") String key);
}
