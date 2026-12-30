package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.AiLlmCallLog;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 模型调用日志数据访问接口，支持按调用标识去重核对及按轮次统计。
 */
@Mapper
public interface AiLlmCallLogMapper extends BaseMapper<AiLlmCallLog> {
    @Select("SELECT * FROM log_llm_call WHERE call_id = #{callId}")
    AiLlmCallLog selectByCallId(@Param("callId") String callId);

    @Select("SELECT COUNT(*) FROM log_llm_call WHERE turn_id = #{turnId}")
    long countByTurnId(@Param("turnId") String turnId);

    // 商店验收每轮最多三笔，多取一笔即可识别超限。
    @Select("SELECT * FROM log_llm_call WHERE turn_id = #{turnId} ORDER BY call_id LIMIT 4")
    java.util.List<AiLlmCallLog> receipts(@Param("turnId") String turnId);
}
