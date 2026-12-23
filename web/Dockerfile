FROM node:22.14.0-bookworm-slim AS build
WORKDIR /app/web
COPY package.json package-lock.json ./
RUN npm ci
COPY ./ ./
RUN npm run build

FROM node:22.14.0-bookworm-slim AS runtime
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0
WORKDIR /app/web
RUN groupadd --system --gid 10001 nextjs && useradd --system --uid 10001 --gid nextjs nextjs
COPY --from=build --chown=nextjs:nextjs /app/web/.next/standalone ./
COPY --from=build --chown=nextjs:nextjs /app/web/.next/static ./.next/static
USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
