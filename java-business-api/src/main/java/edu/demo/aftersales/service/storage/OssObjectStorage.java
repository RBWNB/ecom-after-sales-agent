package edu.demo.aftersales.service.storage;

import com.aliyun.sdk.service.oss2.OSSClient;
import com.aliyun.sdk.service.oss2.credentials.CredentialsProvider;
import com.aliyun.sdk.service.oss2.credentials.EnvironmentVariableCredentialsProvider;
import com.aliyun.sdk.service.oss2.exceptions.ServiceException;
import com.aliyun.sdk.service.oss2.models.DeleteObjectRequest;
import com.aliyun.sdk.service.oss2.models.GetObjectRequest;
import com.aliyun.sdk.service.oss2.models.PutObjectRequest;
import com.aliyun.sdk.service.oss2.transport.BinaryData;
import java.io.IOException;
import java.time.Duration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 使用 OSS Java SDK V2 存取私有对象，应用层控制下载大小，不向客户端签发链接。
 */
public final class OssObjectStorage implements ObjectStorage {
    private static final Logger LOG = LoggerFactory.getLogger(OssObjectStorage.class);
    private final OSSClient client;
    private final String bucket;

    public OssObjectStorage(String bucket, String region) {
        this(bucket, region, new EnvironmentVariableCredentialsProvider());
    }

    public OssObjectStorage(String bucket, String region, CredentialsProvider credentials) {
        if (!bucket.matches("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]") || !region.matches("[a-z0-9-]{3,40}"))
            throw new IllegalArgumentException("OSS Bucket 或地域配置无效");
        this.bucket = bucket;
        if (!credentials.getCredentials().hasKeys()) throw new IllegalStateException("缺少对象存储凭证");
        client = OSSClient.newBuilder().region(region).credentialsProvider(credentials)
                .connectTimeout(Duration.ofSeconds(5)).readWriteTimeout(Duration.ofSeconds(15))
                .retryMaxAttempts(1).build();
    }

    @Override
    public void put(String key, byte[] bytes, String type) throws IOException {
        try {
            client.putObject(PutObjectRequest.newBuilder().bucket(bucket).key(key)
                    .contentType(type).contentLength(bytes.length).body(BinaryData.fromBytes(bytes)).build());
        } catch (RuntimeException failure) {
            throw storageError("put", failure);
        }
    }

    @Override
    public byte[] read(String key, int limit) throws IOException {
        try (var body = client.getObject(GetObjectRequest.newBuilder().bucket(bucket).key(key).build()).body()) {
            byte[] result = body.readNBytes(limit + 1);
            if (result.length > limit) throw new IOException("对象超过读取上限");
            return result;
        } catch (RuntimeException failure) {
            throw storageError("get", failure);
        }
    }

    @Override
    public void delete(String key) throws IOException {
        try {
            client.deleteObject(DeleteObjectRequest.newBuilder().bucket(bucket).key(key).build());
        } catch (RuntimeException failure) {
            throw storageError("delete", failure);
        }
    }

    private IOException storageError(String operation, RuntimeException failure) {
        // SDK 异常正文可能含签名和凭据，只记录提供方状态与错误类别。
        var service = ServiceException.asCause(failure);
        if (service == null) {
            Throwable cause = failure;
            while (cause.getCause() != null && cause.getCause() != cause) cause = cause.getCause();
            LOG.warn("OSS operation={} cause={}", operation, cause.getClass().getSimpleName());
        } else {
            String code = service.errorCode();
            LOG.warn("OSS operation={} status={} code={}", operation, service.statusCode(),
                    code != null && code.matches("[A-Za-z][A-Za-z0-9]{0,63}") ? code : "Unknown");
        }
        return new IOException("OSS 请求未完成");
    }

    @Override
    public void close() throws Exception {
        client.close();
    }
}
