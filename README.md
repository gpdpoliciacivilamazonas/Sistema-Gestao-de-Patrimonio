# SGPATRI — Sistema de Gestão de Patrimônio

Aplicação Flask com PostgreSQL para cadastrar bens por tipo, encaminhar itens a setores, registrar movimentações e gerar documentos patrimoniais.

## Executar

1. Copie `.env.example` para `.env` e defina uma `SECRET_KEY` forte.
2. Execute `docker compose up --build` na pasta do projeto.
3. Acesse `http://localhost:5000`.

O container cria as tabelas ausentes na primeira inicialização. As alterações desta versão adicionam tabelas para documentos sem apagar tabelas existentes. Se o banco já estiver em uso, faça backup antes de atualizar a imagem.

## Funções

- Cadastro de bens, tipos e características específicas por tipo.
- Situação/localização: patrimônio, setor, manutenção ou baixado; movimentações com histórico.
- Registro de numeração anual de cautela, termo de responsabilidade e termo de entrega.
- Geração de DOCX editável com servidor/recebedor, cargo, matrícula, destino, referência e bens selecionados, além dos campos de assinatura.
- Importação de bens por `.xlsx` ou `.csv`, com tratamento de duplicidade de tombo.
- Modelo oficial de importação disponível na tela **Importar planilha**.

## Colunas compatíveis

O modelo de importação inclui `ITEM`, `OBJETO`, `TIPO`, `MARCA`, `MODELO`, `TOMBO`, `SÉRIE`, `ESPECIFICAÇÃO`, `OBSERVAÇÃO`, `SETOR`, `DATA AQUISIÇÃO` e `VALOR AQUISIÇÃO`. As colunas de material devolvido (`OBJETO`, `MARCA`, `MODELO`, `TOMBO`, `SÉRIE`, `OBSERVAÇÃO`) são reconhecidas. TOMBO e OBJETO são obrigatórios. Setor vazio mantém o bem no patrimônio; setor preenchido vincula o bem ao destino.

Os controles anuais de numeração usam `Nº`, `DESTINO`, `DOCUMENTO/T.E.`, `ESPECIFICAÇÃO` e `SERVIDOR`. A aba `Documentos` do modelo inclui também ano, tipo, data, cargo, matrícula e unidade; pode importar esses registros e a aba `Bens` na mesma operação. Os documentos `.xls` legados devem ser convertidos para `.xlsx` no Excel antes do envio.

Os modelos de cautela e responsabilidade refletem os campos observados nos arquivos de referência. Foram deixados sem nome, matrícula ou itens preenchidos; o gerador também suporta termo de entrega conforme o documento de referência.

## Observações operacionais

A inicialização usa `db.create_all()` para criar as tabelas novas, mas não executa migrações de colunas. Os bens importados mantêm marca/modelo/série/observação em `characteristics` JSONB. A aplicação deve receber autenticação, HTTPS e rotina de backup configuradas antes do uso em produção.
