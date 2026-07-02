### mvp version
### user requirement
user trying to create files and folders, files just has string as content.
files just text, no need supporting other types files.

### non-user requirement
single thread, no concurrency, single user, multiple files and folders

### storage
map<string, Object> files = <filename, file>
node<parent_node, List<node> child_node> folders 

### API Operation
ALL operation should be atomic for folder API operation

create_file   
delete_file
create_folder  ex:create: a/b/c when create folder, we should create all the subfolder in one operation, 
ensure the atomicity, we should create a dummy subtree first, 
after creation success of the dummy subtree then we could link to the original main tree

delete_folder: when delete the folder,all the subfolder should be deleted in one operation
move_file_to_folder
move_folder_to_folder: change the parent_node point to the new parents for the current node


