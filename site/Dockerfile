# The reading room and the MCP server in one small image.
# Build context: this directory, with the export of `stacks export --out data` next to it as ./data .
#   docker build -t stacks .            (a theme of your own: --build-arg STACKS_THEME=./my-theme, inside the context)
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY astro.config.mjs tsconfig.json ./
COPY src ./src
COPY public ./public
ARG STACKS_THEME=
ENV STACKS_THEME=$STACKS_THEME
COPY data ./data
RUN STACKS_DATA=/app/data npm run build && npm prune --omit=dev

FROM node:24-alpine
WORKDIR /app
ENV NODE_ENV=production HOST=0.0.0.0 PORT=8080 STACKS_DATA=/app/data STACKS_TRUST_PROXY=1
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY --from=build /app/data ./data
COPY package.json ./
USER 1000
EXPOSE 8080
CMD ["node", "dist/server/entry.mjs"]
