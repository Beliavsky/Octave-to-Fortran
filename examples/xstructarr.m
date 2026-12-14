% struct arrays: from struct() with cell values, and grown with s(end+1)
t = struct('a', {1, 2, 3}, 'name', 'x');
disp(numel(t)); disp(t(2).a); disp(t(3).name)
s = struct('a', {});
for k = 1:3
  s(end+1).a = k^2;
end
fprintf('%d ', [s.a]); fprintf('\n');
disp(numel(s))
