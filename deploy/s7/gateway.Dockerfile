FROM registry-1.docker.io/library/node:24.19.0-bookworm-slim@sha256:a9f5f7c91a432850b2a8a7797adf5eadb6c733ceed61167806cee7ea7fbc29df AS build
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/vite.config.js ./
COPY web/src ./src
COPY web/customer ./customer
COPY web/prototype ./prototype
COPY web/public ./public
RUN npm run build

FROM registry-1.docker.io/library/nginx:1.28-alpine@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236
COPY deploy/s7/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /build/dist /srv/web
USER nginx
EXPOSE 8080
