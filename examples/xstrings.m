% strings
s = 'Hello World';
fprintf('%s\n', upper(s));
fprintf('%s\n', lower(s));
fprintf('length = %d\n', length(s));
t = strrep(s, 'World', 'Octave')
u = [s(1:5), '!']
r = fliplr('abc')
n = num2str(pi)
n2 = num2str(42)
n3 = num2str(pi, 8)
m = mat2str([1 2; 3 4])
q = sprintf('%d-%d', 3, 4)
if strcmp(s, 'Hello World')
  disp('equal')
end
w = strtrim('   padded   ');
fprintf('[%s]\n', w);
x = str2double('3.75') * 2
fprintf('%s=%g\n', 'x', x);
fprintf('%6.3f %6.3f\n', [1 2; 3 4]);
fprintf('%d %s\n', 5, 'five');
line = repmat('-', 1, 20)
