# The website, without the tools that built it.
ARG NODE_IMAGE=node:22-trixie-slim

FROM ${NODE_IMAGE} AS build
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /src
# The version of pnpm is in package.json.
RUN corepack enable pnpm
# Dependencies first, so a source change does not reinstall them.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/pnpm pnpm install --frozen-lockfile --store-dir=/pnpm
COPY next.config.ts tsconfig.json ./
COPY src src
RUN pnpm build

FROM ${NODE_IMAGE}
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /app
COPY --from=build /src/.next/standalone ./
COPY --from=build /src/.next/static .next/static
USER node
CMD ["node", "server.js"]
