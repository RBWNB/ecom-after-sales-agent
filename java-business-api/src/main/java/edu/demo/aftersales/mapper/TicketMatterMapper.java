package edu.demo.aftersales.mapper;

import java.util.List;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.entity.TicketMatter;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 提供事项锁定、当前工单指针更新和会话归属范围内的只读上下文。
 */
@Mapper
public interface TicketMatterMapper extends BaseMapper<TicketMatter> {
    @Select("SELECT * FROM ticket_matter WHERE matter_id = #{matterId} FOR UPDATE")
    TicketMatter selectByIdForUpdate(@Param("matterId") String matterId);

    @Update("UPDATE ticket_matter SET current_ticket_id = #{ticketId} WHERE matter_id = #{matterId}")
    int updateCurrentTicket(@Param("matterId") String matterId, @Param("ticketId") String ticketId);

    @Select("""
            SELECT t.ticket_id, t.matter_id, t.status, t.order_id, m.original_goal AS customer_goal
            FROM ticket_matter m
            JOIN service_ticket t ON t.ticket_id = m.current_ticket_id AND t.matter_id = m.matter_id
            WHERE m.customer_id = #{customerId} AND m.agent_thread_id = #{threadId}
            ORDER BY m.created_at DESC, m.matter_id DESC
            """)
    List<ServiceTicket> selectCurrentTickets(@Param("customerId") String customerId,
                                             @Param("threadId") String threadId);
}
