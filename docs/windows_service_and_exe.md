# Compilación del `.exe` y Servicio de Windows

## 1. Generar `ADNReplication.exe`
En Windows PowerShell dentro de la carpeta del proyecto:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

Esto crea `.venv`, instala dependencias (`requirements.txt`) y compila:
```text
dist\ADNReplication.exe
```

## 2. Configurar junto al `.exe`
1. Copie `.env.example` como `.env` en la misma carpeta donde coloque `ADNReplication.exe`.
2. Configure `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_SOURCE_SCHEMA=adn`, `DB_CHARSET=latin1`.
3. Para el piloto inicial, puede limitar temporalmente:
   ```env
   WORKER_ALLOWED_BRANCHES=ADN001,ADN002
   ```

## 3. Modos de ejecución del mismo `.exe`
- **Interfaz gráfica moderna (Control Center):** doble clic en `ADNReplication.exe`.
- **Servicio de Windows (requiere Administrador):**
  - Desde la GUI: pestaña **Servicio y Config** → *Instalar Servicio* / *Iniciar Servicio* / *Detener Servicio*.
  - Desde consola elevada:
    ```powershell
    .\ADNReplication.exe --install-service
    .\ADNReplication.exe --start-service
    .\ADNReplication.exe --service-status
    .\ADNReplication.exe --stop-service
    .\ADNReplication.exe --remove-service
    ```
- **Worker en consola / pruebas:**
  ```powershell
  .\ADNReplication.exe --dry-run --once
  .\ADNReplication.exe --worker
  ```
- **Drift / reconciliación:**
  ```powershell
  .\ADNReplication.exe --reconcile --branches ADN001,ADN002
  .\ADNReplication.exe --reconcile --branches ADN001 --apply
  ```
