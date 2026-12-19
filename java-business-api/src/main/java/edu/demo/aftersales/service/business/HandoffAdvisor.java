package edu.demo.aftersales.service.business;

import edu.demo.aftersales.dto.HandoffSuggestion;
import edu.demo.aftersales.dto.HandoffSuggestion.Intent;
import edu.demo.aftersales.entity.PortalAccount;
import java.util.Set;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/20
 * @Description 按意图注册只读业务建议。实现需复核领取人和事件序号，无可用建议时返回空。
 */
public interface HandoffAdvisor {
    Set<Intent> intents();

    HandoffSuggestion suggestion(PortalAccount actor, String id, long seq, Intent intent, boolean unclear);
}
