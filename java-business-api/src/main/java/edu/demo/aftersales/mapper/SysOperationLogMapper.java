package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.SysOperationLogEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface SysOperationLogMapper extends BaseMapper<SysOperationLogEntity> {
    @Select("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'SUBMIT_REFUND' AND result = 'SUCCESS' AND request_id = #{requestId}")
    long countSuccessfulRefundAuditByRequestId(@Param("requestId") String requestId);
}
