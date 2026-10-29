package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.AiLlmCallLogEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface AiLlmCallLogMapper extends BaseMapper<AiLlmCallLogEntity> {
    @Select("SELECT * FROM ai_llm_call_log WHERE call_id = #{callId}")
    AiLlmCallLogEntity selectByCallId(@Param("callId") String callId);

    @Select("SELECT COUNT(*) FROM ai_llm_call_log WHERE turn_id = #{turnId}")
    long countByTurnId(@Param("turnId") String turnId);
}
