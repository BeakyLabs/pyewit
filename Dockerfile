ARG ROLE=platform
FROM scratch AS platform
COPY --chmod=a=rX web/dist/ /web/dist/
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
