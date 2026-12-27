FROM scratch
ARG ROLE
COPY --chmod=0555 bin/${ROLE} /forgia
USER 65532:65532
ENTRYPOINT ["/forgia"]
CMD ["serve"]
