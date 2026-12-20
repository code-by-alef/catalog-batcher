# CatalogBatcher

- Use Python 3.11 ou superior, FastAPI e SQLite. Mantenha o código e os commits em inglês, a interface em português e o README bilíngue.
- No Windows, execute `CatalogBatcher.bat` ou use `CatalogBatcher.bat --check` para verificar o lançador sem abrir o navegador. Rode `python -m unittest discover -s tests -v` na raiz do projeto.
- Valide todo o CSV antes da gravação, preserve os zeros à esquerda do SKU, armazene preços em centavos e revalide duplicatas no banco dentro da transação de gravação.
- Permita corrigir ou retirar linhas da prévia antes da confirmação. Use a mesma validação de produto no cadastro manual e na importação. Exporte o catálogo no formato CSV aceito pelo importador.
- Use dados fictícios e SQLite temporário para testes. Mantenha dados de usuários, ambientes virtuais e caminhos privados fora do Git.
- Trabalhe em branches específicas. A publicação e o merge exigem autorização explícita.
