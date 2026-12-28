import os
import program

def list_running_programs() -> list[str]:
    process_list = sorted(set(program.getProcesslist()), key=str.lower)
    return process_list



if __name__ == "__main__":
    process_list = list_running_programs()
    for process in process_list:
        print(process)