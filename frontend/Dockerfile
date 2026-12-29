# 前端镜像（D01）：node:22-alpine 构建静态资源，nginx:alpine 提供页面并代理 /api。
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 18080
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget -q -O - http://127.0.0.1:18080/healthz >/dev/null || exit 1
CMD ["nginx", "-g", "daemon off;"]
