package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.Set;
import java.util.TreeMap;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 校验上传元数据和规范化解析快照，Java计算权威摘要并拒绝不完整定位。
 */
@Component
public class KnowledgeContent {
    private final ObjectMapper json;
    private final KnowledgeSettings settings;
    public KnowledgeContent(ObjectMapper json, KnowledgeSettings settings) { this.json=json;this.settings=settings; }
    public String format(String name, byte[] data) {
        String extension=name==null ? "" : name.substring(name.lastIndexOf('.')+1).toLowerCase(java.util.Locale.ROOT);
        if (!Set.of("txt","md","docx","pdf").contains(extension)) throw new IllegalArgumentException("仅支持 TXT、Markdown、DOCX 和文字型 PDF");
        if (data.length==0 || data.length>settings.maxBytes) throw new IllegalArgumentException("文件体积超限");
        if (extension.equals("pdf") && !new String(data,0,Math.min(5,data.length),StandardCharsets.US_ASCII).equals("%PDF-"))
            throw new IllegalArgumentException("PDF 文件头无效");
        if (extension.equals("docx") && (data.length<4 || data[0]!='P' || data[1]!='K')) throw new IllegalArgumentException("DOCX 文件头无效");
        return extension;
    }
    /** 上传意图由服务端补齐临时显示值，草稿不能走旧的仅快照确认路径。 */
    public JsonNode uploadMetadata(JsonNode input,String format) {
        if (input==null || !input.path("draft").asBoolean(false)) return metadata(input);
        if (input.size()!=5 || !input.path("draft").isBoolean() || !input.path("assist").isBoolean()
                || !input.path("mineru").isBoolean() || input.path("mineru").asBoolean() && !"pdf".equals(format))
            throw new IllegalArgumentException("无效草稿");
        ObjectNode draft=json.createObjectNode();
        draft.put("request_id",text(input,"request_id",128,true));
        draft.put("title",text(input,"title",200,true)).put("category","待填写").put("synthetic",true);
        for(String key:List.of("product_refs","material_refs","aliases")) draft.putArray(key);
        metadata(draft);
        return draft.put("draft",true).put("assist",input.path("assist").booleanValue())
                .put("mineru",input.path("mineru").booleanValue()).putNull("synthetic");
    }
    public JsonNode readMetadata(Object raw) {
        try { return json.readTree((String)raw); }
        catch(java.io.IOException e) { throw new IllegalStateException("元数据不可读"); }
    }
    public JsonNode metadata(JsonNode input) {
        Set<String> fields=Set.of("request_id","title","category","product_refs","material_refs","aliases","synthetic");
        if (input==null || !input.isObject()) throw new IllegalArgumentException("缺少文档元数据");
        input.fieldNames().forEachRemaining(k->{ if (!fields.contains(k)) throw new IllegalArgumentException("元数据包含未知字段"); });
        String request=text(input,"request_id",128,true);
        if (!request.matches("[A-Za-z0-9_.-]{1,128}")) throw new IllegalArgumentException("无效请求标识");
        ObjectNode result=json.createObjectNode(); result.put("request_id",request);
        result.put("title",text(input,"title",200,true)); result.put("category",text(input,"category",120,true));
        for (String key:List.of("product_refs","material_refs","aliases")) {
            JsonNode values=input.path(key);
            if (!values.isArray() || values.size()>32) throw new IllegalArgumentException("商品、面料与别名须为至多32项列表");
            var target=result.putArray(key);
            for (JsonNode item:values) {
                if (!item.isTextual() || item.asText().isBlank() || item.asText().length()>120) throw new IllegalArgumentException("无效关联标识");
                target.add(item.asText().strip());
            }
        }
        if (!input.path("synthetic").isBoolean()) throw new IllegalArgumentException("须声明是否为演示资料");
        result.put("synthetic",input.path("synthetic").booleanValue()); return result;
    }
    public String snapshot(JsonNode input) {
        if (input==null || input.size()!=3 || input.path("schema_version").asInt()!=1
                || !"parser-v1".equals(input.path("parser_version").asText()) || !input.path("blocks").isArray()
                || input.path("blocks").isEmpty() || input.path("blocks").size()>settings.maxBlocks)
            throw new IllegalArgumentException("解析快照无效");
        int ordinal=0; long characters=0;
        for (JsonNode block:input.path("blocks")) {
            if (block.size()!=5 || !block.path("ordinal").isIntegralNumber() || block.path("ordinal").asInt()!=ordinal++
                    || !Set.of("paragraph","table_header","table_row").contains(block.path("kind").asText())
                    || !block.path("heading_path").isArray() || block.path("heading_path").size()>6
                    || !block.path("text").isTextual() || block.path("text").asText().isBlank()
                    || !block.path("locator").isObject() || block.path("locator").isEmpty())
                throw new IllegalArgumentException("解析片段无效");
            for (JsonNode heading:block.path("heading_path")) if (!heading.isTextual() || heading.asText().length()>1000)
                throw new IllegalArgumentException("标题路径无效");
            var names=block.path("locator").fieldNames();
            while (names.hasNext()) {
                String name=names.next(); JsonNode value=block.path("locator").path(name);
                if (!Set.of("page","paragraph","table","row").contains(name) || !value.isIntegralNumber() || value.asInt()<1)
                    throw new IllegalArgumentException("原文定位无效");
            }
            String text=block.path("text").asText();
            if (!text.equals(java.text.Normalizer.normalize(text,java.text.Normalizer.Form.NFC)) || text.indexOf('\r')>=0
                    || text.chars().anyMatch(c->c<32 && c!='\n' && c!='\t')) throw new IllegalArgumentException("正文未规范化");
            characters+=text.codePointCount(0,text.length());
        }
        if (characters>settings.maxCharacters) throw new IllegalArgumentException("解析正文超限");
        return encode(input);
    }
    public String encode(Object value) {
        try { return json.writeValueAsString(canonical(json.valueToTree(value))); }
        catch (java.io.IOException failure) { throw new IllegalArgumentException("无效JSON",failure); }
    }
    private Object canonical(JsonNode node) {
        if (node.isObject()) { var sorted=new TreeMap<String,Object>(); node.fields().forEachRemaining(e->sorted.put(e.getKey(),canonical(e.getValue()))); return sorted; }
        if (node.isArray()) { var list=new java.util.ArrayList<Object>(); node.forEach(n->list.add(canonical(n))); return list; }
        return node;
    }
    private static String text(JsonNode input,String key,int max,boolean required) {
        JsonNode node=input.path(key);
        if (!node.isTextual() || node.asText().length()>max || node.asText().indexOf(0)>=0 || required && node.asText().isBlank())
            throw new IllegalArgumentException("字段无效："+key);
        return node.asText().strip();
    }
    public static String hash(byte[] data) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data)); }
        catch (java.security.NoSuchAlgorithmException failure) { throw new IllegalStateException(failure); }
    }
    public static String hash(String text) { return hash(text.getBytes(StandardCharsets.UTF_8)); }
}
