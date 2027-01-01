.DEFAULT_GOAL := help

.PHONY: help prerequisites cluster-create argocd-install argocd-projects bootstrap verify demo service-a-check precheck-kubeconfig lint validate verify-gitops-release ci destroy

help:
	@echo "Targets: prerequisites cluster-create argocd-install argocd-projects bootstrap verify demo service-a-check precheck-kubeconfig lint validate verify-gitops-release ci destroy"

prerequisites:
	@./scripts/check-prerequisites.sh

cluster-create:
	@./bootstrap/kind/create-cluster.sh

argocd-install:
	@./bootstrap/argocd/install.sh

argocd-projects:
	@./bootstrap/argocd/apply-platform-projects.sh

bootstrap:
	@./scripts/bootstrap-platform.sh

verify:
	@./scripts/verify-platform.sh

demo:
	@./scripts/demo.sh

service-a-check:
	@./scripts/check-service-a.sh

precheck-kubeconfig:
	@./scripts/precheck-kubeconfig.sh

lint:
	@./scripts/lint.sh

validate:
	@./scripts/validate.sh

verify-gitops-release:
	@./scripts/verify-gitops-release.sh

ci:
	@./tests/static/test-makefile.sh
	@ruby tests/static/test-supply-chain-pins.rb
	@PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -q -s precheck
	@$(MAKE) lint
	@$(MAKE) validate
	@$(MAKE) verify-gitops-release

destroy:
	@./bootstrap/destroy.sh
