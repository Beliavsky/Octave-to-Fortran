% ftell and fseek (bof, cof, eof, numeric origins); statements fseek(...); and fgetl(fid); keep their effect
fid = fopen('ft_tmp.txt', 'w');
disp(ftell(fid))
fprintf(fid, 'hello\n12 34\n');
p = ftell(fid); disp(p)
fclose(fid);
fid = fopen('ft_tmp.txt', 'r');
disp(ftell(fid))
s = fgetl(fid); disp(s); disp(ftell(fid))
st = fseek(fid, 0, 'bof'); disp(st)
s = fgetl(fid); disp(s)
fseek(fid, -6, 'eof');
s = fgetl(fid); disp(s)
fseek(fid, 2, -1); disp(fgetl(fid))
st = fseek(fid, 100, 'bof'); disp(st); disp(ftell(fid))
fclose(fid); delete('ft_tmp.txt');
fid = fopen('ft_tmp2.txt', 'w'); fprintf(fid, 'header\n1 2\n'); fclose(fid);
fid = fopen('ft_tmp2.txt', 'r');
fgetl(fid);
x = fscanf(fid, '%d'); disp(x')
fclose(fid); delete('ft_tmp2.txt');
