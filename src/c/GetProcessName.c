#include <stdio.h>
#include <windows.h>
#include <tlhelp32.h>
#include <stdbool.h>
#include <stdlib.h>
#include <wchar.h>
#include <string.h>

typedef struct Lprogram{
    wchar_t **name;
    int maxlen;
    int len;
}Lprograms;

static bool initPrograms(Lprograms* programs, bool cover){
    if(cover){
        free(programs->name);
        programs->name = (wchar_t**)malloc(sizeof(wchar_t*) * 2);
        programs->maxlen = 2;
        programs->len = 0;
    }
    else{
        programs->name = (wchar_t**)malloc(sizeof(wchar_t*) * 2);
        programs->maxlen = 2;
        programs->len = 0;
    }

    return true;
}

static bool insertProgram(Lprograms* programs, wchar_t* name){
    size_t bytes = (wcslen(name) + 1) * sizeof(wchar_t);
    wchar_t *s = malloc(bytes);

    if (s == NULL)
        return false;

    memcpy(s, name, bytes);

    if(programs->len >= programs->maxlen){
        programs->maxlen *= 2;
        programs->name = (wchar_t**)realloc(programs->name, sizeof(wchar_t*) * programs->maxlen);
    }

    programs->name[programs->len++] = s;
    return true;
}


static bool GetProcessName(Lprograms* programs){
    if(programs == NULL) return false;
    PROCESSENTRY32W pe32;
    pe32.dwSize = sizeof(PROCESSENTRY32W);
    HANDLE hProcessSnapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (hProcessSnapshot == INVALID_HANDLE_VALUE){
        printf("Error: %d\n", GetLastError());
        return 0;
    }
    if(!Process32FirstW(hProcessSnapshot, &pe32)){
        printf("Error: %d\n", GetLastError());
        CloseHandle(hProcessSnapshot);
        return 0;
    }
    while(TRUE){
        #ifdef EXINFO
            printf("%ls\n", pe32.szExeFile);
        #endif
        insertProgram(programs, pe32.szExeFile);
        if(!Process32NextW(hProcessSnapshot, &pe32)){

        DWORD error = GetLastError();
        bool isNoMoreFiles = false;
        error == ERROR_NO_MORE_FILES ?
            (printf("No more processes\n"), isNoMoreFiles = true) :
            fprintf(stderr, "Error: %lu\n", error);

            CloseHandle(hProcessSnapshot);
            return isNoMoreFiles;
        }
    }
}


__declspec(dllexport)
void FreeProgramList(wchar_t **list, int len){
    for(int i = 0; i < len; i++){
        free(list[i]);
    }
    free(list);
}


__declspec(dllexport)
wchar_t **GetProgramList(int *len){
    Lprograms programs;
    initPrograms(&programs, false);
    GetProcessName(&programs);
    *len = programs.len;
    return programs.name;
}

#if defined TEST
    int main(){
        Lprograms programs;
        initPrograms(&programs, false);
        GetProcessName(&programs);
        for(int i = 0; i < programs.len; i++){
            printf("%ls\n", programs.name[i]);
        }
        return 0;
    }
#endif