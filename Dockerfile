ARG ROLE=platform
FROM scratch AS platform
COPY --chmod=0444 web/dist/*.html web/dist/*.svg web/dist/*.txt /web/dist/
COPY --chmod=0444 web/dist/brand/* /web/dist/brand/
COPY --chmod=0444 web/dist/assets/* /web/dist/assets/
ENV FORGIA_WEB_ADDRESS=:8080
FROM scratch AS gateway
FROM scratch AS runner
FROM scratch AS sandboxmanager
FROM ${ROLE}
ARG ROLE=platform
COPY --chmod=0555 bin/${ROLE} /forgia
USER 65532:65532
ENTRYPOINT ["/forgia"]
CMD ["serve"]
