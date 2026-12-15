# The dashboard image, in TWO stages ("multi-stage build"):
#   1. a Node image builds the static files (HTML, JS, CSS) into dist/
#   2. a small nginx image serves them; Node is not in the final image at all

FROM node:22-slim AS build
WORKDIR /dashboard
COPY package.json package-lock.json .npmrc ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /dashboard/dist /usr/share/nginx/html
