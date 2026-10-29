package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.TicketStatusHistory;
import org.apache.ibatis.annotations.Mapper;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 工单状态历史数据访问接口，持久化各次已确认的状态流转。
 */
@Mapper
public interface TicketStatusHistoryMapper extends BaseMapper<TicketStatusHistory> {
}
