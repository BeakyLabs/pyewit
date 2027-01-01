ARG ROLE=platform
FROM scratch AS platform
COPY --chmod=a=rX web/dist/ /web/dist/
ENV PYEWIT_WEB_ADDRESS=:8080
FROM scratch AS gateway
FROM scratch AS runner
FROM scratch AS sandboxmanager
FROM ${ROLE}
ARG REVISION
ARG VERSION
ARG IMAGE

LABEL org.opencontainers.image.title="$IMAGE" \
      org.opencontainers.image.source="https://github.com/BeakyLabs/pyewit" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.version="$VERSION"
ARG ROLE=platform
ADD bin/${ROLE}.tar /
COPY --chmod=0555 bin/${ROLE} /pyewit
USER 65532:65532
ENTRYPOINT ["/pyewit"]
CMD ["serve"]
