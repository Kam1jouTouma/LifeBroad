/*
构造进程树
*/
#include <stdio.h>
#include <windows.h>
#include <tlhelp32.h>
#include <stdbool.h>
#include <stdlib.h>
#include <wchar.h>
#include <limits.h>
#include <stdint.h>
#include <locale.h>

typedef struct processinfosimple{
    DWORD pid; //进程ID
    DWORD ppid; //父进程ID
    wchar_t name[MAX_PATH]; //进程名称
}processInfoSimple;

typedef struct Lprograms{
    processInfoSimple *process;
    int maxlen;
    int len;
}Lprograms,*pLprograms;

//树节点结构体
typedef struct treenode{
    processInfoSimple Info;
    struct treenode* parent;  //父节点
    struct treenode* firstChild; //第一个子节点
    struct treenode* nextSibling; //下一个兄弟节点
}TreeNode, *pTreeNode;

static void freePrograms(Lprograms* programs){
    if(programs == NULL) return;

    free(programs->process);
    programs->process = NULL;
    programs->maxlen = 0;
    programs->len = 0;
}

static bool initPrograms(Lprograms* programs, bool cover){
    if(programs == NULL) return false;

    processInfoSimple *process = malloc(sizeof(*process) * 2);
    if(process == NULL) return false;

    if(cover) freePrograms(programs);
    programs->process = process;
    programs->maxlen = 2;
    programs->len = 0;
    return true;
}

static bool insertProgram(Lprograms* programs, const PROCESSENTRY32W* pe32){
    if(programs == NULL || programs->process == NULL || pe32 == NULL) return false;

    if(programs->len >= programs->maxlen){
        if(programs->maxlen > INT_MAX / 2) return false;
        int maxlen = programs->maxlen * 2;
        if((size_t)maxlen > SIZE_MAX / sizeof(processInfoSimple)) return false;

        processInfoSimple *process = realloc(programs->process, sizeof(*process) * maxlen);
        if(process == NULL) return false;
        programs->process = process;
        programs->maxlen = maxlen;
    }

    processInfoSimple *p = &programs->process[programs->len];
    p->pid = pe32->th32ProcessID;
    p->ppid = pe32->th32ParentProcessID;
    wcsncpy(p->name, pe32->szExeFile, MAX_PATH - 1);
    p->name[MAX_PATH - 1] = L'\0';
    programs->len++;
    return true;
}

static bool GetProcessInfo(Lprograms* programs){
    if(programs == NULL){
        SetLastError(ERROR_INVALID_PARAMETER);
        return false;
    }
    if(programs->process == NULL && !initPrograms(programs, false)){
        SetLastError(ERROR_NOT_ENOUGH_MEMORY);
        return false;
    }
    //创建快照
    PROCESSENTRY32W pe32;
    pe32.dwSize = sizeof(PROCESSENTRY32W);
    HANDLE hProcessSnapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if(hProcessSnapshot == INVALID_HANDLE_VALUE) return false;
    //开启第一个进程
    if(!Process32FirstW(hProcessSnapshot, &pe32)){
        DWORD error = GetLastError();
        CloseHandle(hProcessSnapshot);
        SetLastError(error);
        return false;
    }
    //遍历读取进程
    while(TRUE){
        #ifdef EXINFO
            printf("%ls\n", pe32.szExeFile);
        #endif
        if(!insertProgram(programs, &pe32)){
            CloseHandle(hProcessSnapshot);
            SetLastError(ERROR_NOT_ENOUGH_MEMORY);
            return false;
        }
        if(!Process32NextW(hProcessSnapshot, &pe32)){
            DWORD error = GetLastError();
            CloseHandle(hProcessSnapshot);
            if(error == ERROR_NO_MORE_FILES) return true;
            SetLastError(error);
            return false;
        }
    }
}

static pTreeNode findParent(pTreeNode root, int len, pTreeNode node){
    if(node->Info.ppid == 0) return root;

    for(int i = 0; i < len; i++){
        pTreeNode parent = &root[i + 1];
        if(parent->Info.pid != node->Info.ppid) continue;

        //沿候选父节点向上检查，避免把自己接到自己的子树下
        for(pTreeNode p = parent; p != NULL; p = p->parent){
            if(p == node) return root;
        }
        return parent;
    }
    return root; //快照里找不到父进程
}

static bool createProcessTree(Lprograms* programs, pTreeNode* root){
    if(root == NULL) return false;
    *root = NULL;
    if(programs == NULL || programs->len < 0) return false;
    if(programs->len > 0 && programs->process == NULL) return false;

    //第0个节点是虚拟根，其余节点和进程列表一一对应
    pTreeNode tree = calloc((size_t)programs->len + 1, sizeof(TreeNode));
    if(tree == NULL) return false;
    for(int i = 0; i < programs->len; i++){
        tree[i + 1].Info = programs->process[i];
    }

    //从当前节点向上找，遇到已经接好的父链就停
    for(int i = 0; i < programs->len; i++){
        pTreeNode node = &tree[i + 1];
        while(node != tree && node->parent == NULL){
            node->parent = findParent(tree, programs->len, node);
            node = node->parent;
        }
    }

    //倒序头插，同一父节点的孩子保持原来的快照顺序
    for(int i = programs->len; i > 0; i--){
        pTreeNode node = &tree[i];
        pTreeNode parent = node->parent;
        node->nextSibling = parent->firstChild;
        parent->firstChild = node;
    }

    *root = tree;
    return true;
}

//返回虚拟根，所有节点共用一块内存
__declspec(dllexport)
pTreeNode GetProcessTree(void){
    Lprograms programs = {0};
    pTreeNode root = NULL;
    DWORD error = ERROR_SUCCESS;

    if(!GetProcessInfo(&programs)){
        error = GetLastError();
    }
    else if(!createProcessTree(&programs, &root)){
        error = ERROR_NOT_ENOUGH_MEMORY;
    }
    freePrograms(&programs);
    if(root == NULL) SetLastError(error);
    return root;
}

__declspec(dllexport)
void FreeProcessTree(pTreeNode root){
    free(root);
}

#if defined TEST
    int main(){
        setlocale(LC_CTYPE, ".UTF8");
        pTreeNode root = GetProcessTree();
        if(root == NULL){
            fprintf(stderr, "Error: %lu\n", GetLastError());
            return 1;
        }

        //先看第一个孩子，没有孩子就找兄弟，没有兄弟就往上退
        pTreeNode node = root->firstChild;
        int depth = 0;
        while(node != NULL){
            printf("%*s[%lu] %ls\n", depth * 2, "", node->Info.pid, node->Info.name);
            if(node->firstChild != NULL){
                node = node->firstChild;
                depth++;
                continue;
            }
            while(node->parent != root && node->nextSibling == NULL){
                node = node->parent;
                depth--;
            }
            node = node->nextSibling;
        }
        FreeProcessTree(root);
        return 0;
    }
#endif
