package edu.demo.aftersales.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import edu.demo.aftersales.entity.TicketSupplement;
import org.apache.ibatis.annotations.Mapper;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 写入按操作去重的工单补充记录，并读取坐席查看所需的追加快照。
 */
@Mapper
public interface TicketSupplementMapper extends BaseMapper<TicketSupplement> {
}
