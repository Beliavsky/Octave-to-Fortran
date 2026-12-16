% textscan(fid, '%q') and '%s' (with a count): a cell holding the cell of words
fid = fopen('xtextscan_names.txt');
C = textscan(fid, '%q');
fclose(fid);
L = C{1};
fprintf('%d\n', numel(L));
for k = 1:numel(L)
  fprintf('[%s]\n', L{k});
end
fid = fopen('xtextscan_names.txt');
C = textscan(fid, '%s', 2);
fclose(fid);
w = C{1}; fprintf('%d [%s] [%s]\n', numel(w), w{1}, w{2});
