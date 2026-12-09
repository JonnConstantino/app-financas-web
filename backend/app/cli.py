from __future__ import annotations

import argparse
import getpass
import os
import sys

from app.application.auth_service import create_owner_account, reset_owner_password_cli
from app.application.dataset_service import ensure_dataset_state, rotate_dataset_epoch
from app.core.config import get_settings
from app.infrastructure.db.session import build_engine, build_session_factory


def _read_secret_password(env_var: str | None = None, prompt: str = "Senha (mín. 12 caracteres): ") -> str:
    if env_var and os.getenv(env_var):
        return os.environ[env_var]
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass(prompt)
    confirm = getpass.getpass("Confirme a senha: ")
    if first != confirm:
        raise ValueError("As senhas digitadas não coincidem.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Utilitário administrativo seguro do servidor Meu App de Finanças.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init_cmd = sub.add_parser("init-owner", help="Cria o proprietário inicial e inicializa identidade do dataset.")
    init_cmd.add_argument("--username", required=True, help="Nome de usuário local (ex.: jhonatan)")
    init_cmd.add_argument("--display-name", required=True, help="Nome de exibição")
    init_cmd.add_argument("--timezone", default=None, help="Fuso financeiro (padrão: FINANCIAL_TIMEZONE)")
    init_cmd.add_argument(
        "--password-env",
        default=None,
        help="Nome de variável de ambiente contendo a senha (uso não-interativo controlado).",
    )

    reset_cmd = sub.add_parser("reset-password", help="Redefine a senha do proprietário e revoga todas as sessões web.")
    reset_cmd.add_argument("--username", required=True)
    reset_cmd.add_argument("--password-env", default=None)

    sub.add_parser("rotate-epoch", help="Rotaciona o epoch do dataset (obrigatório após restauração autoritativa).")
    sub.add_parser("check-config", help="Valida configurações e imprime resumo sem segredos.")

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "check-config":
        print(f"app_env={settings.app_env}")
        print(f"app_origin={settings.app_origin}")
        print(f"financial_timezone={settings.financial_timezone}")
        print(f"cookie_secure={settings.cookie_secure}")
        print(f"protocol_version={settings.protocol_version}")
        print(f"schema_version={settings.schema_version}")
        return 0

    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)

    with session_factory() as db:
        try:
            if args.command == "init-owner":
                password = _read_secret_password(args.password_env)
                owner = create_owner_account(
                    db,
                    username=args.username,
                    display_name=args.display_name,
                    password=password,
                    financial_timezone=args.timezone or settings.financial_timezone,
                )
                dataset = ensure_dataset_state(db, settings)
                print(f"Proprietário criado: username={owner.username} id={owner.id}")
                print(f"Dataset pronto: datasetId={dataset.dataset_id} epoch={dataset.epoch}")
                return 0

            if args.command == "reset-password":
                password = _read_secret_password(args.password_env, prompt="Nova senha (mín. 12 caracteres): ")
                owner = reset_owner_password_cli(db, username=args.username, new_password=password)
                print(f"Senha redefinida e sessões web revogadas para username={owner.username}.")
                return 0

            if args.command == "rotate-epoch":
                dataset = rotate_dataset_epoch(db, settings)
                print(f"Novo epoch emitido: datasetId={dataset.dataset_id} epoch={dataset.epoch}")
                return 0
        except ValueError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
