package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.*;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 对照权威快照验证父子块、Unicode原文位置和完整覆盖，生成跨语言一致清单。
 */
@Component
public class KnowledgeChunkManifest {
    private final KnowledgeContent content;
    private final ObjectMapper json;
    private final KnowledgeSettings settings;
    public KnowledgeChunkManifest(KnowledgeContent content,ObjectMapper json,KnowledgeSettings settings) {
        this.content=content;this.json=json;this.settings=settings;
    }
    public String validate(String version,JsonNode snapshot,JsonNode chunks) {
        if (!chunks.isArray() || chunks.isEmpty() || chunks.size()>settings.maxBlocks) throw new IllegalArgumentException("块清单无效");
        var parents=new HashMap<String,JsonNode>();var ends=new HashMap<String,Integer>();var counts=new HashMap<String,Integer>();
        int ordinal=0,expectedSource=0;
        for (JsonNode row:chunks) {
            if (row.size()!=7 || !row.path("ordinal").isIntegralNumber() || !row.path("ordinal").canConvertToInt() || row.path("ordinal").asInt()!=ordinal++
                    || !row.path("text").isTextual() || row.path("text").asText().isEmpty()
                    || !KnowledgeContent.hash(row.path("text").asText()).equals(row.path("text_hash").asText())) throw new IllegalArgumentException("块摘要或顺序无效");
            var meta=row.path("metadata");int source=integer(meta,"source_ordinal");
            if (source<0 || source>=snapshot.path("blocks").size()) throw new IllegalArgumentException("源段落无效");
            JsonNode block=snapshot.path("blocks").get(source);
            if (meta.size()!=6 || !meta.path("heading_path").equals(block.path("heading_path"))
                    || !meta.path("source_kind").equals(block.path("kind")) || !row.path("locator").equals(block.path("locator"))) throw new IllegalArgumentException("块来源无效");
            int start=integer(meta,"start"),end=integer(meta,"end");String text=block.path("text").asText();
            if (start<0 || end<=start || end>text.codePointCount(0,text.length())
                    || !text.substring(text.offsetByCodePoints(0,start),text.offsetByCodePoints(0,end)).equals(row.path("text").asText())) throw new IllegalArgumentException("块不是连续原文");
            String parent=version+":p:"+source,id=row.path("chunk_id").asText();
            if (row.path("parent_id").isNull()) {
                if (source!=expectedSource++ || !parent.equals(id) || !"parent".equals(meta.path("kind").asText())
                        || start!=0 || end!=text.codePointCount(0,text.length())) throw new IllegalArgumentException("父块不完整");
                parents.put(parent,row);ends.put(parent,0);counts.put(parent,0);
            } else {
                if (!parent.equals(row.path("parent_id").asText()) || !parents.containsKey(parent)
                        || source!=expectedSource-1 || !"child".equals(meta.path("kind").asText())
                        || !id.equals(parent+":c:"+counts.get(parent)) || start!=ends.get(parent)) throw new IllegalArgumentException("父子关系或覆盖无效");
                counts.put(parent,counts.get(parent)+1);ends.put(parent,end);
            }
        }
        if (parents.size()!=snapshot.path("blocks").size()) throw new IllegalArgumentException("缺少父块");
        for (var entry:parents.entrySet()) if (counts.get(entry.getKey())==0 || !ends.get(entry.getKey()).equals(entry.getValue().path("metadata").path("end").asInt())) throw new IllegalArgumentException("子块未完整覆盖");
        return hash(chunks);
    }
    public String hash(JsonNode rows) {
        ArrayNode entries=json.createArrayNode();
        for (JsonNode row:rows) {
            var entry=json.createObjectNode();
            for (String key:List.of("chunk_id","ordinal","parent_id","text_hash","locator","metadata")) entry.set(key,row.get(key));
            entries.add(entry);
        }
        return KnowledgeContent.hash(content.encode(entries));
    }
    public JsonNode children(JsonNode chunks) {
        var values=new TreeMap<String,String>();
        for (JsonNode row:chunks) if (!row.path("parent_id").isNull()) values.put(row.path("chunk_id").asText(),row.path("text_hash").asText());
        ArrayNode result=json.createArrayNode();values.forEach((id,hash)->result.add(json.createObjectNode().put("chunk_id",id).put("text_hash",hash)));return result;
    }
    private static int integer(JsonNode node,String key) {
        JsonNode value=node.path(key);
        if (!value.isIntegralNumber() || !value.canConvertToInt()) throw new IllegalArgumentException("位置无效");return value.intValue();
    }
}
