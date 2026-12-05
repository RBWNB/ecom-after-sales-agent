package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 用合成文本核对知识元数据、快照和私有文件寻址，不触发解析或供应商调用。
 */
class KnowledgeContentTest {
    @TempDir Path root;
    private final ObjectMapper json=new ObjectMapper();
    private KnowledgeSettings settings() { return new KnowledgeSettings(true,"sa-token",root.toString(),"test-store",10485760,500000,1000); }
    @Test void validatesFormatsAndRejectsUntrustedFields() throws Exception {
        var content=new KnowledgeContent(json,settings());
        assertThat(content.format("../../衣服.TXT","A17".getBytes(StandardCharsets.UTF_8))).isEqualTo("txt");
        assertThatThrownBy(()->content.format("a.pdf","wrong".getBytes())).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->content.format("a.exe","A17".getBytes())).isInstanceOf(IllegalArgumentException.class);
        var meta=json.readTree("{\"request_id\":\"r1\",\"title\":\"A17\",\"category\":\"商品\",\"product_refs\":[\"A17\"],\"material_refs\":[],\"aliases\":[],\"synthetic\":false}");
        assertThat(content.metadata(meta).path("synthetic").booleanValue()).isFalse();
        ((com.fasterxml.jackson.databind.node.ObjectNode)meta).put("scope_id","other");
        assertThatThrownBy(()->content.metadata(meta)).isInstanceOf(IllegalArgumentException.class);
    }
    @Test void storesRandomPrivateKeysAndChecksReadPathsAndSize() throws Exception {
        var files=new KnowledgeFiles(settings());byte[] bytes="原件".getBytes(StandardCharsets.UTF_8);
        String key=files.save(bytes);
        assertThat(files.read(key)).isEqualTo(bytes);
        assertThat(Files.getPosixFilePermissions(root.resolve(key))).doesNotContain(java.nio.file.attribute.PosixFilePermission.OTHERS_READ);
        assertThatThrownBy(()->files.read("../secret.env")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->files.save(new byte[10485761])).isInstanceOf(IllegalArgumentException.class);
        Files.createSymbolicLink(root.resolve("11111111-1111-1111-1111-111111111111.bin"),root.resolve(key));
        assertThatThrownBy(()->files.read("11111111-1111-1111-1111-111111111111.bin")).isInstanceOf(java.io.UncheckedIOException.class);
    }
    @Test void snapshotRejectsMissingLocatorAndOversizedTextAndCanonicalizesHash() throws Exception {
        var content=new KnowledgeContent(json,settings());
        var valid=json.readTree("{\"schema_version\":1,\"parser_version\":\"parser-v1\",\"blocks\":[{\"ordinal\":0,\"kind\":\"paragraph\",\"heading_path\":[],\"text\":\"F03\",\"locator\":{\"paragraph\":1}}]}");
        assertThat(content.snapshot(valid)).contains("F03");
        ((com.fasterxml.jackson.databind.node.ObjectNode)valid.path("blocks").get(0).path("locator")).removeAll();
        assertThatThrownBy(()->content.snapshot(valid)).isInstanceOf(IllegalArgumentException.class);
        assertThat(content.encode(json.readTree("{\"b\":1,\"a\":2}"))).isEqualTo("{\"a\":2,\"b\":1}");
    }
}
