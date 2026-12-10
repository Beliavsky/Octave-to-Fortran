% file input and output
data = [1 20.5 3; 2 21.25 4; 3 19.75 5];
csvwrite('xfileio_data.csv', data);
D = csvread('xfileio_data.csv')
fprintf('column means: %s\n', num2str(mean(D)));

% a report written line by line, then read back with fgetl
fid = fopen('xfileio_report.txt', 'w');
fprintf(fid, '# id temperature count\n');
for k = 1:size(D, 1)
  fprintf(fid, '%d %.2f %d\n', D(k, 1), D(k, 2), D(k, 3));
end
fclose(fid);

fid = fopen('xfileio_report.txt', 'r');
header = fgetl(fid)
total = 0;
line = fgetl(fid);
while ischar(line)
  v = sscanf(line, '%f');
  total = total + v(2) * v(3);
  line = fgetl(fid);
end
fclose(fid);
fprintf('weighted total %.2f\n', total);

% the same file with the "line == -1" idiom and strsplit
[fid, msg] = fopen('xfileio_report.txt');
count = 0;
while true
  s = fgetl(fid);
  if s == -1
    break
  end
  if s(1) == '#'
    continue
  end
  parts = strsplit(s, ' ');
  count = count + str2double(parts{3});
end
fclose(fid);
fprintf('count total %d\n', count);

% fscanf into a matrix, skipping the header line
fid = fopen('xfileio_report.txt');
skip = fgetl(fid);
M = fscanf(fid, '%f', [3 Inf])'
fclose(fid);

% save -ascii and load, in command syntax
xfileio_vals = M(:, 2)';
save -ascii xfileio_vals.txt xfileio_vals
load xfileio_vals.txt
xfileio_vals
fprintf('file exists: %d\n', exist('xfileio_vals.txt', 'file'));
delete('xfileio_data.csv');
delete('xfileio_report.txt');
delete('xfileio_vals.txt');
fprintf('after delete: %d\n', exist('xfileio_vals.txt', 'file'));
f = fopen('xfileio_missing.txt')
