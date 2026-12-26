/* MAG.exe: runs app\launch.py with the Python that is installed beside it. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <windows.h>

int WINAPI wWinMain(HINSTANCE self, HINSTANCE previous, PWSTR line, int show) {
  static wchar_t exe[4096], home[4096], script[4200];
  DWORD size = GetModuleFileNameW(NULL, exe, 4096);
  if (!size || size >= 4096) return 1;
  wcscpy(home, exe);
  *wcsrchr(home, L'\\') = 0;
  wsprintfW(script, L"%s\\app\\launch.py", home);
  SetEnvironmentVariableW(L"MAG_EXE", exe);

  int count = 0;
  wchar_t **given = CommandLineToArgvW(GetCommandLineW(), &count);
  PyConfig config;
  PyConfig_InitIsolatedConfig(&config);
  config.parse_argv = 0;
  config.write_bytecode = 0;
  PyStatus status = PyConfig_SetString(&config, &config.home, home);
  if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.program_name, exe);
  if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.run_filename, script);
  if (!PyStatus_Exception(status)) status = PyConfig_SetArgv(&config, count, given);
  if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
  PyConfig_Clear(&config);
  if (PyStatus_Exception(status)) {
    MessageBoxW(NULL, L"O MAG n\u00e3o conseguiu iniciar. Instale o programa de novo.", L"MAG", MB_ICONERROR);
    return 1;
  }
  return Py_RunMain();
}
