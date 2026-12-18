# Frontend — build do Vite e serve via nginx (com proxy /api → backend)
FROM node:20-alpine AS build
WORKDIR /app
ARG VITE_BRAND_PROFILE=aurora
ENV VITE_BRAND_PROFILE=${VITE_BRAND_PROFILE}
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
