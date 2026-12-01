FROM registry-1.docker.io/library/eclipse-temurin:21-jdk-jammy@sha256:d8f38a1b0dd10ea48bfdd161614157d29ef6154ca86371446dcd54cadcda8faf AS build
WORKDIR /build
COPY java-business-api/pom.xml java-business-api/mvnw ./
COPY java-business-api/.mvn ./.mvn
COPY java-business-api/src/main ./src/main
RUN ./mvnw -B -DskipTests package

FROM registry-1.docker.io/library/eclipse-temurin:21-jre-jammy@sha256:a1f290685211bdddc1bae17d9de360807e6e2c21db84111d9420416786905e9c
WORKDIR /opt/s7
COPY --from=build /build/target/after-sales-business-api-0.1.0-SNAPSHOT.jar portal.jar
COPY deploy/s7/java-entry.sh deploy/s7/java-health.sh ./
RUN command -v curl && command -v setpriv && chmod 0555 java-entry.sh java-health.sh
EXPOSE 8080
ENTRYPOINT ["/opt/s7/java-entry.sh"]
