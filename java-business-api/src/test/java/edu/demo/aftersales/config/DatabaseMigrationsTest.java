package edu.demo.aftersales.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import org.flywaydb.core.api.resource.LoadableResource;
import org.junit.jupiter.api.Test;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/04
 * @Description 验证单文件迁移的模式过滤及正文边界。
 */
class DatabaseMigrationsTest {
    @Test
    void exposesOriginalMigrationNamesAndExcludesSectionComments() throws IOException {
        var demo = DatabaseMigrations.resources(false);
        var portal = DatabaseMigrations.resources(true);
        String loginScript = "V8__add_portal_accounts.sql";

        assertThat(demo.getResources("V", new String[]{".sql"})).extracting(LoadableResource::getFilename)
                .containsExactly("V1__create_persistence_smoke_schema.sql", "V2__seed_demo_order.sql",
                        "V3__create_after_sales_business_tables.sql", "V4__seed_demo_logistics.sql",
                        "V5__create_faq_document.sql", "V6__refund_lifecycle_and_operation_receipts.sql",
                        "V7__add_ticket_matters_and_supplements.sql");
        assertThat(demo.getResource(loginScript)).isNull();
        assertThat(portal.getResources("V", new String[]{".sql"})).extracting(LoadableResource::getFilename)
                .endsWith(loginScript, "V9__live_handoff.sql", "V10__staff_refund_review.sql", "V11__admin_log_center.sql", "V12__create_knowledge_library.sql", "V13__store_order_catalog.sql", "V14__shop_reception.sql", "V15__shop_faq.sql", "V16__delivery_address_review.sql", "V17__storefront_delivery_history.sql", "V18__shop_products.sql", "V19__chat_attachments.sql", "V20__portal_media.sql", "V21__customer_cart.sql",
                        "V22__merge_order_ticket_and_refund_details.sql",
                        "V23__standardize_portal_table_names.sql",
                        "V24__simulated_fulfillment.sql",
                        "V25__login_agent_summary.sql", "V26__logistics_events.sql",
                        "V27__knowledge_version_controls.sql", "V28__customer_message_read.sql",
                        "V29__customer_service_assets.sql", "V30__checkout_assets.sql", "V31__address_book.sql", "V32__review_workbench.sql", "V33__customer_case_actions.sql");
        assertThat(portal.getResource(loginScript).getRelativePath()).isEqualTo(loginScript);
        try (var sql = new java.io.BufferedReader(portal.getResource(loginScript).read())) {
            assertThat(sql.readLine()).isEqualTo("CREATE TABLE portal_account (");
            assertThat(sql.lines()).noneMatch(line -> line.startsWith("-- @"));
        }
    }
}
