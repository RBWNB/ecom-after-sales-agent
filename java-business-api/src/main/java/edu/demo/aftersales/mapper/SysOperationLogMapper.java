package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.SysOperationLog;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 业务审计数据访问接口，支持按请求标识核对退款成功记录。
 */
@Mapper
public interface SysOperationLogMapper extends BaseMapper<SysOperationLog> {
    @Select("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'SUBMIT_REFUND' AND result = 'SUCCESS' AND request_id = #{requestId}")
    long countSuccessfulRefundAuditByRequestId(@Param("requestId") String requestId);
    @Update("UPDATE sys_operation_log SET actor_id = #{actorId} WHERE id = #{id}")
    void assignPortalActor(@Param("id") String id, @Param("actorId") String actorId);
}
