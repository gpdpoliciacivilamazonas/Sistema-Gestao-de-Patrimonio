# Sistema de Patrimônio

Aplicação web inicial para cadastrar bens, configurar características por tipo e acompanhar a localização de cada item. Usa Flask e PostgreSQL; `docker compose` sobe os dois serviços.

## Iniciar

1. Instale o Docker Desktop e inicie o Docker.
2. Copie `.env.example` para `.env` e defina uma `SECRET_KEY` aleatória.
3. Na pasta do projeto, execute `docker compose up --build`.
4. Acesse [http://localhost:5000](http://localhost:5000).

Na primeira inicialização são criados os tipos Informática, Veículo, Mobiliário, Equipamento e Outros, com características iniciais que podem ser alteradas antes do cadastro de bens. Dados ficam no volume `postgres_data`.

## O que já está incluído

- Cadastro e edição de bens, com número patrimonial único, tipo, data e valor de aquisição.
- Tipos configuráveis e campos específicos por tipo (um campo por linha na tela de tipos).
- Setores ativos e inativos.
- Destino inicial no patrimônio ou em um setor.
- Histórico de encaminhamentos, transferências, retornos ao patrimônio, manutenção e baixa, com data e observação.
- Busca por nome, número patrimonial ou setor e filtros por tipo e situação.

## Modelo de dados

`asset_types` guarda o esquema JSONB dos campos específicos; `assets` guarda o bem e suas características JSONB; `sectors` contém os destinos; `movements` mantém o histórico de movimentação. Bens e setores não são removidos do histórico: tipos e setores podem ser desativados.

Este pacote é uma base funcional para desenvolvimento local. Antes de colocar em produção, configure autenticação/perfis, HTTPS, política de backup e migrações de banco. A chave padrão do Flask é apenas para desenvolvimento; substitua-a por um segredo forte.
